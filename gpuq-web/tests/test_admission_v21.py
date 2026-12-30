"""Offline checks for scheduler claim, queue edits, receipts and handoff."""
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import create_app
from models import Job, ResourceLease, Server, db
from schema import ensure_schema
from workflow import PlacementEvent
from scheduler import now, admission_policy_from_settings


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app, _, self.scheduler = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + temp.name + "/test.db",
            "TENSORBOARD_ROOT": temp.name,
            "GPUQ_PLANNER": "active",
        })
        self.client = self.app.test_client()
        self.spec = dict(name="probe", server_name="cedar-02", cwd="/workspace", command="true", gpus="0")
        with self.app.app_context():
            db.session.add(Server(name="cedar-02", host="local", username="sample", gpu_count=4))
            db.session.commit()
        for _ in range(3):
            self.scheduler.inventory.refresh_all()
        self.addCleanup(self.scheduler.inventory.stop)

    def add(self, **params):
        response = self.client.post("/api/jobs", json={**self.spec, **params})
        self.assertEqual(response.status_code, 201, response.json)
        return response.json["id"]

    def test_all_idempotency_receipt_and_tombstone(self):
        headers = {"Idempotency-Key": "nightly"}
        spec = dict(self.spec, gpus="all")
        res = self.client.post("/api/jobs", json=spec, headers=headers)
        self.assertEqual(res.status_code, 201)
        key = res.json["id"]
        self.assertEqual(self.client.get("/api/jobs").json[0]["requested_gpu_list"], [])
        self.assertEqual(self.client.get("/api/jobs/by-key?key=nightly").json["id"], key)
        self.assertEqual(self.client.post("/api/jobs", json=spec, headers=headers).json["id"], key)
        self.assertEqual(self.client.post("/api/jobs", json=self.spec, headers=headers).status_code, 409)
        with patch("scheduler.ssh_manager.launch_screen_job", return_value=True):
            self.scheduler._tick()
        with self.app.app_context():
            job = db.session.get(Job, key)
            self.assertEqual((job.gpu_list(), job.requested_gpus), ([0,1,2,3], "all"))
            receipt = PlacementEvent.query.filter_by(job_id=key).order_by(PlacementEvent.id.desc()).first()
            self.assertEqual(receipt.detail["trigger"], "tick")
        with patch("scheduler.ssh_manager.kill_screen"), patch("scheduler.ssh_manager.screen_exists", return_value=False):
            self.assertEqual(self.client.post(f"/api/jobs/{key}/stop").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/jobs/{key}").status_code, 200)
        self.assertEqual(self.client.post("/api/jobs", json=spec, headers=headers).status_code, 410)

    def test_pause_migration_and_scheduled_start(self):
        key = self.add()
        with self.app.app_context():
            job = db.session.get(Job, key)
            job.notes = "[%s] paused=1" % dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            job.scheduled_after = now() + dt.timedelta(days=3650)
            db.session.commit()
            ensure_schema()
            self.assertTrue(job.paused)
            self.assertEqual(self.scheduler._ordered_queue(), [])
        self.assertIsNone(self.client.get("/api/jobs?status=paused").json[0]["scheduled_after"])
        self.assertEqual(self.client.get("/api/jobs?status=queued&include_paused=0").json, [])
        path = f"/api/jobs/{key}"
        self.assertEqual(self.client.post(path+"/start", json={}).status_code, 409)
        self.assertTrue(self.client.patch(path, json={"notes":"fresh note"}).json["paused"])
        resumed = self.client.post(path+"/resume").json
        self.assertFalse(resumed["paused"])
        self.assertIsNone(resumed["scheduled_after"])
        future = self.client.patch(path, json={"scheduled_after":"+2h"}).json
        self.assertTrue(self.client.post(path+"/pause").json["paused"])
        self.assertEqual(self.client.post(path+"/resume").json["scheduled_after"],future["scheduled_after"])
        self.assertEqual(self.client.post(path+"/start", json={}).status_code, 409)
        self.assertEqual(self.client.patch(path, json={"config_revision":0, "priority":8}).status_code,409)

    def test_pause_after_pick(self):
        key = self.add()
        original = self.scheduler._find_placement
        def race(*a, **kw):
            choice = original(*a, **kw)
            self.assertIsNotNone(choice)
            with self.app.app_context():
                self.assertEqual(self.client.post(f"/api/jobs/{key}/pause").status_code,200)
            return choice
        with patch.object(self.scheduler,"_find_placement",side_effect=race) as pick, \
                patch("scheduler.ssh_manager.launch_screen_job") as launch:
            self.scheduler._tick()
            pick.assert_called_once()
            launch.assert_not_called()
        self.assertEqual(self.client.get(f"/api/jobs/{key}").json["wait_reason"]["status"],"paused")

    def test_scope_changed_during_remote_check(self):
        key = self.add(placement_mode="auto",gpu_count=1,allowed_servers=["cedar-02"])
        path = f"/api/jobs/{key}"
        def reconfigure(server):
            with self.app.app_context():
                self.assertEqual(self.client.patch(path,json={"allowed_servers":["other"]}).status_code,200)
            return [dict(gpu_index=0,name="A40",mem_total=40960,mem_used=0,util=0,processes=[])]
        with patch("scheduler.ssh_manager.get_gpu_metrics_with_processes",side_effect=reconfigure) as probe, \
                patch("scheduler.ssh_manager.launch_screen_job") as launch:
            self.scheduler._tick()
            probe.assert_called_once()
            launch.assert_not_called()
        with self.app.app_context():
            self.assertFalse(ResourceLease.query.count())
            self.assertEqual(db.session.get(Job,key).status,"queued")

    def test_unavailable_workspace_does_not_block_other_job(self):
        bad = self.add(cwd="/missing")
        good = self.add()
        with patch("scheduler.ssh_manager.launch_screen_job", return_value=True):
            self.scheduler._tick()
        with self.app.app_context():
            self.assertEqual(db.session.get(Job,bad).status, "queued")
            self.assertEqual(db.session.get(Job,good).status, "running")
            self.assertEqual(ResourceLease.query.one().job_id,good)

    def test_handoff_requires_reliable_process_data(self):
        key = self.add()
        with self.app.app_context():
            previous=Job(**self.spec, status="completed")
            db.session.add(previous)
            db.session.flush()
            db.session.add(ResourceLease(job_id=previous.id, server_name="cedar-02", gpu_index=0))
            db.session.commit()
            metric=dict(gpu_index=0, name="A40", mem_total=40960,mem_used=0,util=0,
                        processes=[],process_error="SSH timeout")
            with patch("scheduler.ssh_manager.get_gpu_metrics_with_processes",return_value=[metric]), \
                    patch("scheduler.ssh_manager.launch_screen_job") as launch:
                self.scheduler._direct_lease_handoff(Server.query.one(), previous,[0],
                                                      admission_policy_from_settings(self.app))
                launch.assert_not_called()
                self.assertEqual(db.session.get(Job,key).status,"queued")
                self.assertFalse(ResourceLease.query.count())

            metric.pop("process_error")
            db.session.add(ResourceLease(job_id=previous.id, server_name="cedar-02", gpu_index=0))
            db.session.commit()
            with patch("scheduler.ssh_manager.get_gpu_metrics_with_processes",return_value=[metric]), \
                    patch("scheduler.ssh_manager.launch_screen_job",return_value=True):
                self.scheduler._direct_lease_handoff(Server.query.one(), previous,[0],
                                                      admission_policy_from_settings(self.app))
            receipt = PlacementEvent.query.filter_by(job_id=key).order_by(PlacementEvent.id.desc()).first()
            self.assertEqual(receipt.detail["trigger"], "handoff")
            self.assertTrue(receipt.detail["engine"] and receipt.detail["action"])
            self.assertEqual(ResourceLease.query.one().job_id, key)

    def test_missing_log_probe_then_failure_receipt(self):
        with self.app.app_context():
            job = Job(**self.spec, status="running", screen_session="test", log_path="/test.log")
            db.session.add(job)
            db.session.flush()
            db.session.add(ResourceLease(job_id=job.id, server_name="cedar-02", gpu_index=0))
            db.session.commit()
            self.scheduler._notify=lambda *_:None
            with patch("scheduler.ssh_manager.screen_exists",return_value=False), \
                    patch("scheduler.ssh_manager.read_remote_file",side_effect=[
                        TimeoutError(), "[Error reading /test.log: input/output error]",
                        "fatal: Stale file handle\n[gpuq-web] exit_code: 1"]):
                for _ in range(2):
                    self.scheduler._check_running_job(Server.query.one(),job)
                    self.assertEqual(job.status,"running")
                    self.assertEqual(ResourceLease.query.count(),1)
                self.scheduler._check_running_job(Server.query.one(),job)
            self.assertEqual(job.status,"failed")
            self.assertIn("Stale file handle",job.last_error)
            self.assertFalse(ResourceLease.query.count())


if __name__ == "__main__":
    unittest.main()
