#!/usr/bin/env python3
"""Read-only event replay. Reconstruct configured capacity, never launch commands."""
import argparse
import datetime as dt
import json
from math import ceil
from pathlib import Path
import sqlite3
from statistics import median
import sys
import time
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from planner_core import Request, schedule
from plan_solver import Worker


def names(raw):
    try:
        return set(json.loads(raw or "[]"))
    except ValueError:
        return set(raw.split(","))


def trace(path, days):
    db=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    hardware={}
    for row in db.execute("SELECT server_name,gpu_index,name,mem_total FROM gpu_metrics ORDER BY id"):
        hardware[row[0],row[1]]=row[2],row[3]
    fleet={h:set(range(n)) for h,n in db.execute("SELECT name,gpu_count FROM servers WHERE schedule_enabled=1")}
    runs=[]
    omitted=0
    for row in db.execute("""SELECT id,created_at,scheduled_after,launch_hold_s,priority,queue,started_at,finished_at,
          placement_mode,requested_server,server_name,allowed_servers,excluded_servers,requested_gpus,gpus,
          gpu_count,gpu_type,min_gpu_memory_mb,require_contiguous FROM jobs
          WHERE status='completed' AND started_at IS NOT NULL AND finished_at IS NOT NULL
          AND cpu_only=0 AND created_at>=datetime('now',?) ORDER BY created_at,id""",("-"+str(days)+" days",)):
        j=SimpleNamespace(**row)
        parse=dt.datetime.fromisoformat
        ready=max(parse(j.created_at)+dt.timedelta(seconds=j.launch_hold_s or 0),parse(j.scheduled_after or j.created_at))
        duration=max(1,round((parse(j.finished_at)-parse(j.started_at)).total_seconds()))
        hosts={}
        if j.placement_mode=="auto":
            k=j.gpu_count
            for h in (names(j.allowed_servers) or set(fleet))-names(j.excluded_servers):
                ids=set()
                for i in fleet.get(h,()):
                    model,mem=hardware.get((h,i),("",0))
                    if any(t in model.lower() for t in (j.gpu_type or "").lower().split("|")) and mem>=(j.min_gpu_memory_mb or 0):
                        ids.add(i)
                if len(ids)>=k:
                    hosts[h]=ids
        else:
            h=j.requested_server or j.server_name
            raw=j.requested_gpus or j.gpus or ""
            ids=fleet.get(h,set()) if raw.lower()=="all" else {int(i) for i in raw.split(",") if i}
            k=len(ids)
            if ids and ids.issubset(fleet.get(h,set())):
                hosts[h]=ids
        if not k or not hosts:
            omitted+=1
            continue
        req=Request(j.id,k,hosts,contiguous=j.require_contiguous,priority=j.priority or 0)
        runs.append((round((ready-dt.datetime(1970,1,1)).total_seconds()),req,duration,j.queue))
    db.close()
    return fleet,sorted(runs,key=lambda r:(r[0],r[1].id)),omitted


def replay(fleet, runs, solver):
    free={h:set(ids) for h,ids in fleet.items()}
    pending=[]
    running=[]
    waits=[]
    by_size={}
    usage={}
    start=t=runs[0][0]
    cursor=0
    decisions=0
    fragmented=0
    solves=0
    demand={h:{k:10 for k in (2,4,8) if len(ids)>=k} for h,ids in fleet.items()}
    while pending or running or cursor<len(runs):
        for end,h,ids in running:
            if end<=t:
                free[h].update(ids)
        running=[a for a in running if a[0]>t]
        while cursor<len(runs) and runs[cursor][0]<=t:
            pending.append(runs[cursor])
            cursor+=1
        for at,j,_,_ in pending:
            j.age=t-at
        pending.sort(key=lambda r:(-r[1].priority-r[1].age//3600,usage.get(r[3],0),len(r[1].hosts),r[0],r[1].id))
        if pending:
            plan=schedule([r[1] for r in pending],free,{},demand,{},solver)
            solves+=int(plan.engine=="CP-SAT")
            decisions+=1
            selected=plan.placements if solver else plan.baseline
            for at,j,duration,q in pending:
                if j.id not in selected:
                    continue
                h,ids=selected[j.id]
                assert set(ids).issubset(free[h]) and set(ids).issubset(j.hosts[h])
                free[h].difference_update(ids)
                running.append((t+duration,h,ids))
                waits.append(t-at)
                by_size.setdefault(j.count,[]).append(t-at)
            pending=[r for r in pending if r[1].id not in selected]
        future=[r[0] for r in running]+([runs[cursor][0]] if cursor<len(runs) else [])
        if not future:
            break
        nxt=min(future)
        # Count time once per interval if any waiting gang is split across hosts.
        for _,j,_,_ in pending:
            counts=[len(free[h]&ids) for h,ids in j.hosts.items()]
            if max(counts)<j.count<=sum(counts):
                fragmented+=nxt-t
                break
        t=nxt
    return dict(placed=len(waits),unplaced=len(pending),makespan_s=t-start,
                split_wait_s=fragmented,decisions=decisions,cp_sat=solves,
                p95_wait_s=sorted(waits)[ceil(len(waits)*.95)-1] if waits else None,
                mean_wait_s={k:round(sum(v)/len(v),1) for k,v in by_size.items()})


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("database",type=Path)
    p.add_argument("--days",type=int,default=7)
    a=p.parse_args()
    fleet,runs,omitted=trace(a.database,a.days)
    if not runs:
        sys.exit("No completed GPU jobs with compatible inventory")
    worker=Worker()
    try:
        worker.start()
        for _ in range(150):
            if worker([],{},{} ) is not None:break
            time.sleep(.05)
        else:sys.exit("Install requirements-planner.txt in the worker runtime")
        print(json.dumps(dict(eligible=len(runs),omitted=omitted,
            assumptions="Completed jobs only, fixed durations, configured GPUs, no external load, migrations or future release estimates",
            best_fit=replay(fleet,runs,None),batch=replay(fleet,runs,worker)),indent=2))
    finally:
        worker.close()
