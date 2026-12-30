"""No real hosts, historical journals or user output directories are touched."""
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from app import create_app
from models import db, Job, Server
from sandbox import object_file
from ssh_manager import SSHManager
from workflow import Run, Stage, reconcile, ssh_manager, candidates_for


class WorkflowAutomation(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        mock=patch("sandbox.FILES",root)
        mock.start()
        self.addCleanup(mock.stop)
        self.app,_,self.scheduler=create_app({"TESTING":True,
            "SQLALCHEMY_DATABASE_URI":"sqlite:///"+str(root/"test.db"),"TENSORBOARD_ROOT":str(root/"events")})
        self.client=self.app.test_client()
        ctx=self.app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        db.session.add(Server(name="atlas-01",host="test.invalid",username="test",status="online"))
        db.session.commit()
        self.h={"Idempotency-Key":"once"}
        self.plan=dict(project="demo",experiment="trial",workspace="/workspace",scope={"allowed_servers":["atlas-01"]},
                       autopilot={}, stages={"train":{"command":"true","outputs":{"model":"net.pt"}}})

    def submit(self):
        r=self.client.post("/api/v2/runs",json=self.plan,headers=self.h)
        self.assertEqual(r.status_code,201,r.json)
        return r.json["id"]

    def test_breaker_capacity_resume_and_restart(self):
        self.plan.update(autopilot={"pause_after_failures":2},matrix={"seed":[1,2,3,4]})
        rid=self.submit()
        reconcile()
        self.assertEqual(Job.query.count(),2)
        for job in Job.query.all():
            job.status="failed"
            job.exit_code=1
            job.last_error="CUDA out of memory"
        db.session.commit()
        reconcile()
        db.session.remove()
        reconcile()
        self.assertEqual(Job.query.count(),2)
        paused=self.client.get("/api/v2/runs/paused").json["runs"]
        self.assertEqual([r["id"] for r in paused],[rid])
        url=f"/api/v2/runs/{rid}/resume"
        self.assertTrue(self.client.post(url).json["resumed"])
        self.assertFalse(self.client.post(url).json["resumed"])
        reconcile()
        self.assertEqual(Job.query.count(),4)

    def test_mixed_failures_do_not_trip_breaker(self):
        self.plan.update(autopilot={"pause_after_failures":2},matrix={"seed":[1,2,3]})
        self.submit()
        reconcile()
        for job,typ in zip(Job.query.all(),["AssertionError","Stale file handle"]):
            job.status="failed"
            job.exit_code=1
            job.last_error=typ
        db.session.commit()
        reconcile()
        self.assertEqual(Job.query.count(),3)

    def test_ready_marker_and_checkpoint_identity(self):
        self.plan["stages"]["eval"]=dict(command="eval {inputs.path}",needs=["train"],
                                        inputs={"path":"train.model"},when="checkpoint")
        self.submit()
        reconcile()
        source=Stage.query.filter_by(name="train").one()
        job=db.session.get(Job,source.job_id)
        job.status="running"
        job.assigned_server="atlas-01"
        checkpoint=source.attempts[-1]["output_dir"]+"/net.pt"
        object_file(checkpoint).write_bytes(b"model")
        db.session.commit()
        with patch("workflow.collect_events",return_value=True):
            reconcile()
            self.assertEqual(Job.query.count(),1)
            object_file(checkpoint+".ready").touch()
            reconcile()
            reconcile()
        ev=Stage.query.filter_by(name="eval").one()
        self.assertEqual(ev.state,"queued")
        self.assertEqual(Job.query.count(),2)
        self.assertEqual(ev.attempts[0]["inputs"]["path"]["path"],checkpoint)
        self.assertEqual(ev.attempts[0]["inputs"]["path"]["job_id"],job.id)
        self.assertEqual(source.state,"running")
        self.assertEqual(source.artifacts,{})

    def test_only_confirmed_exit_code_and_limited_retry(self):
        self.plan["stages"]["train"].update(command='train "$GPUQ_RESUME_FROM"',
            retry={"max_retries":1,"exit_codes":[1],"resume_from":"model"})
        self.submit()
        reconcile()
        s=Stage.query.one()
        checkpoint=s.attempts[0]["output_dir"]+"/net.pt"
        object_file(checkpoint).write_bytes(b"model")
        object_file(checkpoint+".ready").touch()
        with patch("workflow.collect_events",return_value=True):
            for _ in range(2):
                j=db.session.get(Job,s.job_id)
                j.started_at=datetime.utcnow()
                j.status="failed"
                j.exit_code=1
                j.assigned_server="atlas-01"
                db.session.commit()
                reconcile()
                reconcile()
        self.assertEqual(Job.query.count(),2)
        self.assertEqual(s.state,"failed")
        self.assertIn("GPUQ_RESUME_FROM="+checkpoint,db.session.get(Job,s.job_id).command)
        self.assertEqual(s.attempts[-1]["inputs"]["$resume"]["job_id"],s.attempts[0]["job_id"])

    def test_no_retry_when_lost_or_paused(self):
        self.plan["stages"]["train"].update(retry={"max_retries":1,"exit_codes":[1]})
        self.submit()
        reconcile()
        j=Job.query.one()
        j.paused=True
        db.session.commit()
        reconcile()
        self.assertEqual(Stage.query.one().state,"paused")
        self.assertEqual(self.client.get('/api/v2/groups?activity=1').json[0]["activity"],{"unfinished":1})
        j.status="lost"
        j.started_at=datetime.utcnow()
        j.exit_code=1
        db.session.commit()
        reconcile()
        reconcile()
        self.assertEqual(Stage.query.one().state,"lost")
        self.assertEqual(Job.query.count(),1)

    def test_whole_server_and_paused_queue(self):
        self.submit()
        reconcile()
        job=Job.query.one()
        job.placement_mode="pinned"
        job.requested_gpus="all"
        job.requested_server="atlas-01"
        cards=[dict(name="A100",mem_total=10,mem_used=0,gpu_index=n,schedulable=not n) for n in range(2)]
        hosts=[dict(server="atlas-01",status="online",gpus=cards)]
        self.assertEqual(candidates_for(job,None,hosts)[0]["reason"],"指定卡不可用")
        cards[1]["schedulable"]=True
        self.assertEqual(candidates_for(job,None,hosts)[0]["reason"],"资源初筛通过")
        job.paused=True
        db.session.commit()
        self.assertEqual(self.client.get("/api/v2/queue").json,dict(total=0,oldest=[],paused=1))

    def test_conditions_and_omitted_branch(self):
        for name,cutoff in [("high",.95),("low",.5)]:
            self.plan['stages'][name]=dict(needs=["train"],command="eval",
                condition={"stage":"train","metric":"score","op":">=","value":cutoff})
        rid=self.submit()
        s=Stage.query.filter_by(name="train").one()
        s.state="completed"
        s.results={"metrics":{"score":.85}}
        db.session.commit()
        reconcile()
        self.assertEqual(Stage.query.filter_by(name="high").one().state,"not_applicable")
        self.assertEqual(Stage.query.filter_by(name="low").one().state,"queued")
        self.assertEqual(self.client.get(f"/api/v2/runs/{rid}/progress").json["applicable"],2)

    def test_async_probes_never_block_the_scheduler(self):
        import autopilot
        from threading import Event
        ready=Event()
        with patch.object(autopilot,"MODE","ssh"), patch.object(autopilot,"_probe",side_effect=lambda *_:ready.wait(1)):
            self.assertIsNone(autopilot.verified("atlas-01","/workspace/file"))
            pool,pending=self.app.extensions["checkpoint_probes"]
            try:
                self.assertIsNone(autopilot.verified("atlas-01","/workspace/file"))
                ready.set()
                self.assertTrue(next(iter(pending.values())).result(timeout=2))
                self.assertTrue(autopilot.verified("atlas-01","/workspace/file"))
            finally:
                pool.shutdown()

    def test_example_manifest_in_guide(self):
        import json
        guide=self.client.get("/api/v2/agent-guide?topic=autopilot").get_data(as_text=True)
        plan=json.loads(guide.split("```json")[1].split("```")[0])
        self.assertEqual(self.client.post("/api/v2/plans/preview",json=plan).status_code,200)

    def test_explicit_autopilot_required(self):
        self.plan.pop("autopilot")
        self.plan["stages"]["train"]["retry"]={"max_retries":1,"exit_codes":[1]}
        self.assertEqual(self.client.post("/api/v2/plans/preview",json=self.plan).status_code,422)

    def test_adoption_timeout_never_holds_database_write_lock(self):
        import sqlite3
        self.plan["adopt"]=[dict(variant=0,stage="train",server="atlas-01",output_dir="/workspace/existing")]
        def timeout(*_):
            other=sqlite3.connect(db.engine.url.database,timeout=.1)
            other.execute("BEGIN IMMEDIATE")
            other.rollback()
            other.close()
            raise TimeoutError("offline")
        with patch.object(ssh_manager,"tensorboard_directory",side_effect=timeout):
            r=self.client.post("/api/v2/runs",json=self.plan,headers=self.h)
        self.assertEqual(r.status_code,503)
        self.assertEqual(Run.query.count(),0)
        object_file("/workspace/existing/net.pt").write_bytes(b"model")
        self.submit()
        with patch.object(ssh_manager,"tensorboard_directory",side_effect=timeout):
            self.assertEqual(self.client.post("/api/v2/runs",json=self.plan,headers=self.h).status_code,200)
        reconcile()
        self.assertEqual(Job.query.count(),0)

    def test_tb_missing_keeps_cache(self):
        manager=SSHManager()
        sftp=SimpleNamespace(get_channel=lambda: SimpleNamespace(settimeout=lambda t:None),
                             lstat=lambda path:Path(path).lstat())
        with tempfile.TemporaryDirectory() as tmp, patch.object(manager,"_session",return_value=nullcontext(sftp)):
            root=Path(tmp)
            cache=root/"events.out.tfevents.test"
            self.assertEqual(manager.tensorboard_directory(None,str(root/"absent"),root),(root,False))
            cache.write_bytes(b"old data")
            with self.assertRaises(OSError):
                manager.tensorboard_directory(None,str(root/"absent"),root)
            self.assertEqual(cache.read_bytes(),b"old data")

    def test_external_archive_only_historical_and_verifiable(self):
        import runpy, gzip, json
        script=Path(__file__).resolve().parents[1]/"scripts/archive-snapshots.py"
        api=runpy.run_path(str(script))
        self.submit()
        snap=dict(project="demo",experiment="matrix",protocol="paper",matrix={"dataset":["a"]},
                  cells=[{"at":["a"],"state":"completed","metrics":{"score":.85}}])
        for order,(source,stamp) in enumerate([("X",3),("Y",1),("X",2)]):
            snap["snapshot"]={"source":source,"as_of":f"2026-01-0{stamp}T00:00:00Z"}
            r=self.client.post("/api/v2/import",json=snap,headers={"Idempotency-Key":str(order)})
            self.assertEqual(r.status_code,200)
        dbfile=Path(db.engine.url.database)
        before=dbfile.read_bytes()
        path=dbfile.parent/"snapshots.jsonl.gz"
        summary=api["archive"](dbfile,path)
        self.assertEqual(summary,api["verify"](path))
        self.assertEqual((summary["run"],summary["stage"]),(1,1))
        with gzip.open(path,"rb") as f:
            data=f.read()
        self.assertEqual(json.loads(data.splitlines()[1])["run"]["token"],"2")
        with self.assertRaises(FileExistsError):
            api["archive"](dbfile,path)
        with gzip.open(path,"wb") as f:
            f.write(data.replace(b"0.85",b"0.95"))
        with self.assertRaises(ValueError):
            api["verify"](path)
        self.assertEqual(before,dbfile.read_bytes())

    def test_legacy_activity_and_repeated_lookup(self):
        snap=dict(project="demo",experiment="matrix",protocol="paper",snapshot={"source":"x","as_of":"2026-01-01"},
                  matrix={"dataset":["a","b"]},cells=[{"at":["a"],"state":"completed"},
                                                     {"at":["b"],"state":"observed","message":"N/A (empty)"}])
        self.assertEqual(self.client.post("/api/v2/import",json=snap,headers=self.h).status_code,200)
        for _ in range(2):
            self.assertEqual(self.client.get("/api/v2/groups?activity=1").json[0]["activity"],{"completed":1})
        self.assertEqual(self.client.get("/api/v2/ledger?project=demo&protocol=paper&current=1&activity=1").json[0]["stage_count"],2)
