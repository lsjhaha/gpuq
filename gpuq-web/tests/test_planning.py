import datetime as dt
import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from planner_core import Request, schedule
from planning import predict
from app import create_app
from models import Job,Server,ResourceLease,db
from scheduler import MultiServerScheduler

def cards(n):return set(range(n))

def solve(rows,caps,costs):
    import time
    from plan_solver import Worker
    worker = Worker()
    try:
        worker.start()
        for _ in range(100):
            if worker.proc is None:
                raise unittest.SkipTest("Install requirements-planner.txt in the worker runtime")
            result = worker(rows,caps,costs)
            if result is not None:
                return result
            time.sleep(0.05)
        raise AssertionError("worker timed out")
    finally:
        worker.close()


class BatchTests(unittest.TestCase):
    def test_missing_solver_and_windows_keep_best_fit(self):
        from plan_solver import Worker
        with tempfile.TemporaryDirectory() as state, patch.dict("os.environ",GPUQ_V2_STATE=state), \
                patch("plan_solver.subprocess.Popen") as popen:
            for platform,installed in [("linux",None),("win32",object())]:
                with patch("plan_solver.sys.platform",platform),patch("plan_solver.find_spec",return_value=installed):
                    worker=Worker()
                    plan=schedule([Request(1,1,{"gpu-a":cards(2)})],{"gpu-a":cards(2)},{},{},{},worker)
                    self.assertEqual(plan.engine,"best-fit")
                    self.assertIn(1,plan.placements)
                    self.assertEqual(worker.last_reason,"solver_unavailable")
            popen.assert_not_called()

    def test_joint_beats_sequential_under_equal_scope_counts(self):
        fleet = dict(a=cards(2),b=cards(2),c=cards(2))
        jobs = [Request(1,2,dict(a=cards(2),b=cards(2))),Request(2,2,dict(a=cards(2),c=cards(2))),
                Request(3,2,dict(a=cards(2),c=cards(2)))]
        plan = schedule(jobs,fleet,{}, {},{},solve)
        self.assertEqual(len(plan.baseline),2)
        self.assertEqual(len(plan.placements),3)
        self.assertEqual(plan.placements[1][0],"b")
        self.assertEqual(plan.engine,"CP-SAT")

    def test_contiguous_and_queue_limits(self):
        fleet = dict(a={0,2,3,5},b=cards(2))
        jobs = [Request(1,2,dict(a=cards(6)),contiguous=True,limits=("q",)),
                Request(2,1,fleet,limits=("q",))]
        plan = schedule(jobs,fleet,{}, {},{"q":1},solve)
        self.assertEqual(plan.placements,{1:("a",(2,3))})

    def test_future_four_preserves_two_card_bin_on_timeout(self):
        hosts=dict(a=cards(4),b=cards(2))
        jobs=[Request(1,2,hosts),Request(2,4,dict(a=cards(4)),delay=300)]
        plan=schedule(jobs,hosts,{}, {},{},lambda *_:None)
        self.assertEqual(plan.placements,{1:("b",(0,1))})
        self.assertEqual(plan.reservations[2][2],300)
        self.assertEqual(plan.engine,"best-fit")

    def test_only_declared_bounds_fit_release_window(self):
        full = dict(a=cards(8))
        jobs=[Request(1,8,full),Request(2,4,full,duration=5),Request(3,4,full,bound=300)]
        plan=schedule(jobs,dict(a=cards(4)),dict(a={i:600 for i in range(4,8)}),{}, {})
        self.assertEqual(plan.deadlines,{3:600})
        self.assertEqual(set(plan.placements),{3})
        self.assertEqual(plan.forecast[1][2],600)
        self.assertEqual(len(MultiServerScheduler._plan_constraints(plan,2,set())),8)

    def test_no_unknown_release_and_partial_gang_guard(self):
        hosts=dict(a=cards(8))
        jobs=[Request(1,4,dict(a=cards(4)),age=1900),Request(2,2,hosts)]
        plan=schedule(jobs,dict(a={1,2,4,5}),{}, {},{},protected={"a":1})
        self.assertIsNone(plan.reservations[1][2])
        self.assertEqual(plan.placements[2],("a",(4,5)))
        self.assertFalse(schedule(jobs,dict(a={1,2,4,5}),{}, {},{}).guards)

    def test_prediction_is_conditional_on_elapsed(self):
        self.assertEqual(predict(1200,(100,200),[]),(1200,"progress"))
        self.assertEqual(predict(90,(0,0),[10,150,180,210]),(90,"history"))
        self.assertEqual(predict(300,(0,0),[60]),(0,"unknown"))

    def test_shadow_reports_but_does_not_assign(self):
        with tempfile.TemporaryDirectory() as tmp:
            app,_,scheduler=create_app({"TESTING":True,"GPUQ_PLANNER":"shadow",
                "SQLALCHEMY_DATABASE_URI":"sqlite:///"+tmp+"/test.db","TENSORBOARD_ROOT":tmp})
            with app.app_context():
                job=Job(name="test",server_name="",cwd="/tmp",command="true",placement_mode="auto",
                        gpu_count=2,status="queued")
                db.session.add(job)
                db.session.commit()
                hosts=[dict(server=k,status="online",gpus=[dict(gpu_index=i,name="A40",mem_total=40000,
                          schedulable=True) for i in range(n)]) for k,n in (("four",4),("two",2))]
                with patch.object(scheduler.inventory,"snapshot",return_value=hosts),patch.object(
                        scheduler.inventory,"idle_streak",return_value=10),patch.object(
                        scheduler.planner.worker,"start",return_value=None):
                    self.assertIsNone(scheduler._batch([job]))
                    report=app.test_client().get("/api/v2/schedule").json
                    self.assertEqual(report["jobs"][0]["server"],"two")
                    client=app.test_client()
                    response=client.get("/api/v2/schedule/frames")
                    self.assertEqual(response.json["frames"][0]["jobs"][0]["gpus"],[0,1])
                    self.assertEqual(client.get("/api/v2/schedule/frames",
                        headers={"If-None-Match":response.headers["ETag"]}).status_code,304)
                    self.assertEqual(job.status,"queued")
                    self.assertEqual(ResourceLease.query.count(),0)
                    scheduler.planner.default_mode="active"
                    active=scheduler._batch([job],("four",[0,1],{i:hosts[0]["gpus"][i] for i in range(2)}))
                    self.assertEqual(active.placements[job.id][0],"two")

    def test_backfill_does_not_drop_reservation_on_next_tick(self):
        with tempfile.TemporaryDirectory() as tmp:
            app,_,scheduler=create_app({"TESTING":True,"GPUQ_PLANNER":"active",
                "SQLALCHEMY_DATABASE_URI":"sqlite:///"+tmp+"/test.db","TENSORBOARD_ROOT":tmp})
            with app.app_context():
                instant=dt.datetime.utcnow()
                def job(name,count,**kwargs):
                    return Job(name=name,server_name="one",cwd="/tmp",command="true",placement_mode="auto",
                               gpu_count=count,created_at=instant,**kwargs)
                big=job("big",4,launch_hold_s=600,status="queued")
                long=job("long",2,status="queued")
                short=job("short",2,notes="gpuq_runtime_bound_s=90",status="queued")
                db.session.add_all([big,long,short])
                db.session.commit()
                hosts=[dict(server="one",status="online",gpus=[dict(gpu_index=i,name="A40",mem_total=40000,
                          schedulable=True) for i in range(4)])]
                with patch.object(scheduler.inventory,"snapshot",return_value=hosts),patch.object(
                        scheduler.inventory,"idle_streak",return_value=10),patch.object(
                        scheduler,"_prepare_reservation",return_value=True):
                    plan=scheduler._batch([long,short,big])
                    self.assertIn(short.id,plan.deadlines)
                    self.assertNotIn(long.id,plan.placements)
                    short.status="running"
                    short.started_at=instant
                    short.assigned_server="one"
                    short.gpus="0,1"
                    for i in range(2):
                        db.session.add(ResourceLease(job_id=short.id,server_name="one",gpu_index=i))
                    db.session.commit()
                    plan=scheduler._batch([long,big])
                    self.assertIn(big.id,plan.reservations)
                    self.assertNotIn(long.id,plan.placements)
                    short.status="completed"
                    ResourceLease.query.delete()
                    big.launch_hold_s=0
                    db.session.commit()
                    self.assertEqual(scheduler._batch([long,big]).placements,{big.id:("one",(0,1,2,3))})




class FlowTests(unittest.TestCase):
    def test_queue_outside_planner_window_is_visible_without_forecast(self):
        from planning import ScheduleFrames
        log = ScheduleFrames()
        report = dict(mode="active",at="1",elapsed_ms=1,queued=100,engine="CP-SAT",
            trigger="tick",proposal={},baseline={},hosts=[],running=[],
            jobs=[dict(id=i,server="",gpus=[],action="wait",reason="capacity") for i in range(48)])
        queue = [Job(id=i,name="test-"+str(i),command="private",placement_mode="auto",
                     gpu_count=2,cpu_only=False) for i in range(100)]
        log.publish(report, {}, {}, {}, {}, queue)
        jobs=log.read()["frames"][0]["jobs"]
        self.assertEqual([j["id"] for j in jobs],list(range(100)))
        self.assertEqual(len(report["jobs"]),48)
        self.assertEqual(jobs[-1],dict(id=99,name="test-99",count=2,action="wait",
                         reason="window",server="",gpus=[],eta_s=None))

    def test_flow_retains_assignments_without_publishing_raw_telemetry(self):
        from planning import ScheduleFrames
        log = ScheduleFrames(capacity=2)
        self.assertEqual(log.read(),dict(count=0,frames=[]))
        fleet = {"a":{0:{"name":"A40","processes":[{"cmd":"private"}]},1:{"name":"A40"}}}
        def record(at, cards, action, eta):
            report = dict(mode="active",at=str(at),elapsed_ms=4,queued=1,engine="CP-SAT",
                trigger="tick",proposal={},baseline={},hosts=[dict(server="a")],
                running=[dict(id=1,name="train",server="a",eta_s=eta)],
                jobs=[dict(id=2,server="a",gpus=[1],action=action)])
            log.publish(report,fleet,{"a":{1}}, {1:cards},{2:("a",[1])})
        record(1,[0],"reserve",500)
        record(2,[0],"reserve",470)
        self.assertEqual(log.read()["count"],1)
        self.assertEqual(log.read()["frames"][0]["running"][0]["eta_s"],470)
        record(3,[0],"backfill",410)
        self.assertEqual(log.read(True)["frames"][0]["at"],"1")
        record(4,[1],"backfill",380)
        history = log.read(True)
        self.assertEqual([r["at"] for r in history["frames"]],["3","4"])
        self.assertEqual(history["frames"][0]["running"][0]["gpus"],[0])
        self.assertEqual(history["frames"][1]["hosts"][0]["indices"],[0,1])
        self.assertNotIn("private",str(history))


if __name__=="__main__":
    unittest.main()
