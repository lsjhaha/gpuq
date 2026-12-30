"""Isolated queue, solver and display regression tests. No SSH connections."""
import datetime as dt
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from app import create_app
from models import Job, ResourceLease, Server, db
from planner_core import Request, schedule
from planning import detail


class PlanningTests(unittest.TestCase):
    def test_reservations_share_neither_queue_nor_io_slot(self):
        fleet = {"one":set(range(4))}
        for key in ("io/archive", "queue/train"):
            jobs = [Request(i,2,fleet,delay=300,duration=3600,limits=(key,)) for i in [1,2]]
            jobs.append(Request(3,2,fleet))
            plan=schedule(jobs,fleet,{}, {},{key:1})
            self.assertEqual(set(plan.reservations),{1})
            self.assertEqual(set(plan.placements),{3})
            self.assertEqual(plan.wait_reasons,{2:"reservation_limit"})
            self.assertNotIn(2,plan.forecast)
            jobs[0].duration=180
            jobs[1].delay=480
            self.assertEqual(set(schedule(jobs,fleet,{}, {},{key:1}).reservations),{1,2})

    def test_one_hundred_machines_fit_worker_budget(self):
        fleet={str(i):set(range(8)) for i in range(100)}
        def fallback(rows,caps,costs):
            self.assertLessEqual(sum(len(r[3]) for r in rows),3500)
            return None
        fallback.last_reason = "timeout"
        for n,k,count in [(5,1,4000),(2,4,14000),(48,4,336000)]:
            plan=schedule([Request(i,k,fleet) for i in range(n)],fleet,{}, {},{},fallback)
            self.assertEqual(plan.candidate_count,count)
            self.assertLessEqual(plan.solver_candidates,3500)
            self.assertEqual(plan.fallback_reason,"timeout")
            self.assertEqual(len(plan.placements),n)
            self.assertEqual(len({(h,i) for h,ids in plan.placements.values() for i in ids}),n*k)
        busy=schedule([Request(1,1,fleet)],{}, {}, {},{},fallback)
        self.assertEqual(busy.fallback_reason,"")

    def test_summary_records_fragmentation(self):
        fleet={"a":set(range(4)),"b":set(range(4))}
        free={"a":{0,1},"b":{0,1,2}}
        jobs=[Request(3,4,fleet)]
        plan=schedule(jobs,free,{}, {},{})
        row=detail(plan,jobs,free,fleet,{},[],{},"active",1,"tick")["jobs"][0]
        self.assertEqual(row["reason"],"split")
        self.assertFalse(plan.placements)

    def test_waiting_gang_can_win_equal_capacity_and_solver_response_is_checked(self):
        fleet={"a":{0,1}}
        jobs=[Request(1,1,fleet),Request(2,1,fleet),Request(3,2,fleet,age=1800)]
        plan=schedule(jobs,fleet,{}, {},{},lambda *args:[(3,0)])
        self.assertEqual(set(plan.placements),{3})
        for invalid in [[(3,0),(3,0)],[(3,-1)],[(3,0),(2,0)],["bad"]]:
            plan=schedule(jobs,fleet,{}, {},{},lambda *args:invalid)
            self.assertEqual(set(plan.placements),{1,2})
            self.assertEqual(plan.fallback_reason,"invalid_solution")

    def test_previous_assignment_is_display_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            app,_,scheduler=create_app({"TESTING":True,"GPUQ_PLANNER":"active",
                "SQLALCHEMY_DATABASE_URI":"sqlite:///"+tmp+"/test.db","TENSORBOARD_ROOT":tmp})
            with app.app_context():
                def task(name,**kwargs):
                    return Job(name=name,server_name="offline",cwd="/tmp",command="true",
                               placement_mode="auto",gpu_count=1,created_at=dt.datetime.utcnow(),**kwargs)
                paused=task("hold",paused=True,status="queued")
                active=task("known",status="running",assigned_server="offline",assigned_gpus="3")
                ready=task("waiting",status="queued")
                db.session.add_all([active,paused,ready,Server(name="offline",gpu_count=4,host="private",
                    username="runner",last_seen=dt.datetime.utcnow())])
                db.session.commit()
                hosts=[dict(server="offline",status="offline",gpus=[])]
                with patch.object(scheduler.inventory,"snapshot",return_value=hosts),patch(
                        "operations.record_plan") as record:
                    plan=scheduler._batch([ready,paused])
                    self.assertFalse(plan.placements)
                    frame=record.call_args[0][0]
                    self.assertEqual((frame["queued"],frame["paused_count"]),(1,1))
                    self.assertEqual(frame["running"][0]["action"],"unverified")
                    self.assertEqual(frame["running"][0]["gpus"],[3])
                    self.assertEqual(frame["hosts"][0]["available"],[])
                    self.assertEqual(frame["hosts"][0]["indices"],[0,1,2,3])
                    self.assertNotIn("private",str(frame))
                    self.assertEqual(ResourceLease.query.count(),0)


if __name__=="__main__":
    unittest.main()
