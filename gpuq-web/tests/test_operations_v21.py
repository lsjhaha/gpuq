"""Isolated job cursors, read-only host checks, and historical analytics."""
import datetime as dt
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import create_app
from models import Job, Server, db
from operations import History, Change, diagnosis, longest


class OperationsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.app, _, self.scheduler = create_app(dict(TESTING=True,TENSORBOARD_ROOT=temp.name,
            SQLALCHEMY_DATABASE_URI="sqlite:///"+str(root/"jobs.db")))
        self.client=self.app.test_client()
        with self.app.app_context():
            for name in ("cedar-01","cedar-02"):
                db.session.add(Server(name=name,host="local",username="sample",gpu_count=4))
            db.session.commit()
        for i in range(3):
            self.scheduler.inventory.refresh_all()
        self.addCleanup(self.scheduler.inventory.stop)
        self.history=History(self.scheduler.inventory,root/"ops.db")
        self.app.extensions["ops_history"]=self.history
        self.conn=sqlite3.connect(self.history.path)
        self.addCleanup(self.conn.close)
        self.history.init(self.conn)
        self.history.initialized=True
        data=dict(name="probe",server_name="cedar-02",cwd="/workspace",command="true",gpus="all",
                  queue="lab",tags=["agent:codex"])
        response=self.client.post("/api/jobs",json=data)
        self.assertEqual(response.status_code,201,response.json)
        self.key=response.json["id"]

    def get(self,suffix):
        r=self.client.get("/api/v2/ops/"+suffix)
        self.assertEqual(r.status_code,200,r.json)
        return r.json

    def test_cursor_filters_and_rollback(self):
        data=self.get("changes?since=0")
        self.assertEqual([e["status"] for e in data["events"]],["queued"])
        self.assertEqual(self.get("changes")["events"],[])
        path="/api/jobs/"+str(self.key)
        self.client.post(path+"/pause")
        self.client.post(path+"/resume")
        with self.app.app_context():
            db.session.get(Job,self.key).paused=True
            db.session.flush()
            db.session.rollback()
        data=self.get("changes?since=1&project=lab")
        self.assertEqual([e["status"] for e in data["events"]],["paused","queued"])
        self.assertEqual(self.get("changes?since=1&project=other")["revision"],data["revision"])
        self.assertEqual(self.client.get("/api/v2/ops/changes?since=777").status_code,400)

    def test_page_bound(self):
        with self.app.app_context():
            db.session.add_all([Change(job_id=i,project="lab",at=dt.datetime.utcnow(),status="failed") for i in range(205)])
            db.session.commit()
        a=self.get("changes?since=0&events=failed")
        self.assertTrue(a["more"])
        b=self.get("changes?since="+str(a["revision"])+"&events=failed")
        self.assertEqual([e["id"] for e in a["events"]+b["events"]],list(range(205)))
        self.assertFalse(b["more"])

    def test_host_scope_and_cache(self):
        url="/api/v2/ops/compatibility"
        with patch("ssh_manager.ssh_manager.execute",return_value=(0,"","")) as execute:
            cached=self.client.post(url,json={"job_id":self.key}).json
            self.assertFalse(cached["compatible"])
            execute.assert_not_called()
            live=self.client.post(url,json=dict(job_id=self.key,probe=True,allowed_servers=["cedar-01"]))
            self.assertEqual(live.json["compatible"],["cedar-02"])
            self.assertTrue(all(c.args[0].name=="cedar-02" for c in execute.call_args_list))
            self.assertEqual(next(x for x in live.json["servers"] if x["allowed"])["required"],4)
            self.assertEqual(self.client.post(url,json=dict(cwd="/workspace",paths=["../bad"])).status_code,400)
        self.assertEqual(longest([0,1,3,7,8,9]),3)

    def test_sample_history_reservations_and_usage(self):
        now=dt.datetime.utcnow()
        at=int(now.replace(tzinfo=dt.timezone.utc).timestamp())
        f=dict(at=now.isoformat()+"Z",trigger="tick",mode="active",engine="cp-sat",queued=1,
               proposal=dict(gpus=4),baseline=dict(gpus=2),hosts=[],running=[],
               jobs=[dict(id=self.key,server="cedar-02",action="reserve",gpus=[0,1,2,3])])
        with self.conn:
            self.history.sample(self.conn,at)
            self.history.save(self.conn,f)
            self.history.save(self.conn,f)
            self.history.save(self.conn,dict(f,queued=0,jobs=[],at=(now+dt.timedelta(seconds=1)).isoformat()+"Z"))
        a=self.get("frames?limit=1")
        self.assertTrue(a["more"])
        self.assertEqual(self.get("frames?before="+a["frames"][0]["at"].replace("+","%2B"))["frames"],[f])
        with self.app.app_context():
            j=db.session.get(Job,self.key)
            j.assigned_gpus="0,1,2,3"
            j.assigned_server="cedar-02"
            j.status="running"
            j.started_at=now-dt.timedelta(hours=2)
            db.session.commit()
        stats=self.get("summary?days=1")
        self.assertEqual(stats["ticks"],3)
        self.assertEqual(stats["reservations"]["matched"],1)
        self.assertAlmostEqual(stats["agents"][0]["hours"],8,places=1)
        self.assertEqual(stats["agents"][0]["project"],"codex")
        self.assertTrue(stats["samples"])
        with self.conn:
            self.history.prune(self.conn,at+32*86400)
        self.assertEqual(self.get("frames")["frames"],[])

    def test_recovery_read_only(self):
        with self.app.app_context():
            j=db.session.get(Job,self.key)
            j.status="lost"
            j.finished_at=dt.datetime.utcnow()
            j.assigned_server="cedar-02"
            j.log_path="/tmp/fake"
            db.session.commit()
        self.assertEqual(self.get("recovery")["items"][0]["category"],"退出回执缺失")
        with patch("ssh_manager.ssh_manager.read_remote_file",return_value="CUDA out of memory\n[gpuq-web] exit_code: 1"):
            r=self.get(f"jobs/{self.key}/inspect")
            self.assertEqual((r["exit_code"],r["category"]),(1,"显存不足"))
        self.assertEqual(self.client.get("/api/jobs/"+str(self.key)).json["status"],"lost")
        self.assertEqual(diagnosis("Stale file handle","failed")[0],"存储异常")

    def test_shared_failure_group(self):
        key=self.client.post("/api/jobs",json=dict(server_name="cedar-02",cwd="/other",command="true",
                                                  name="another",gpus="0")).json["id"]
        with self.app.app_context():
            for number in (key,self.key):
                j=db.session.get(Job,number)
                j.status="failed"
                j.finished_at=dt.datetime.utcnow()
                j.last_error=f"OSError: Stale file handle: '/mnt/shared/data/f{number}'"
            db.session.commit()
        self.assertEqual(self.get("recovery")["clusters"],[dict(path="/mnt/shared/data",count=2)])

    def test_public_operations_discovery_and_origin(self):
        operations=self.client.get("/api/v2/capabilities").json["operations"]
        self.assertEqual(operations["recovery"],"GET /api/v2/ops/recovery")
        paths=self.client.get("/api/v2/openapi.json").json["paths"]
        params=paths["/api/v2/ops/changes"]["get"]["parameters"]
        self.assertEqual({p["name"] for p in params},{"since","project","events"})
        self.assertIn("requestBody",paths["/api/v2/ops/compatibility"]["post"])
        self.assertEqual(self.client.get("/api/v2/ops/recovery",headers={"Host":"not-trusted.invalid"}).status_code,400)
        self.assertEqual(self.client.post("/api/v2/ops/compatibility",json={"job_id":self.key},
                                         headers={"Origin":"https://not-trusted.invalid"}).status_code,403)

    def test_sandbox_probe_uses_simulated_files_and_directory(self):
        from sandbox import object_file
        url="/api/v2/ops/compatibility"
        data=dict(job_id=self.key,probe=True,paths=["/workspace/weights.bin"])
        with tempfile.TemporaryDirectory() as tmp,patch("sandbox.FILES",Path(tmp)):
            self.assertFalse(self.client.post(url,json=data).json["compatible"])
            object_file(data["paths"][0]).write_bytes(b"\xff")
            self.assertEqual(self.client.post(url,json=data).json["compatible"],["cedar-02"])
            spec=dict(cwd="/workspace",probe=True,allowed_servers=["cedar-02"])
            self.assertEqual(self.client.post(url,json=dict(spec,output="/workspace/model files")).json["compatible"],["cedar-02"])
            self.assertFalse(self.client.post(url,json=dict(spec,output="/workspace/../missing")).json["compatible"])
