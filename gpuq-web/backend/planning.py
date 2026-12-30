"""Adapt a single fleet snapshot to the planner. Never submit or migrate from here."""
import datetime as dt
import json
import math
import re
import time
from threading import Lock
from collections import Counter, defaultdict, deque
from statistics import median
from sqlalchemy.orm import lazyload
from models import Job, ResourceLease, Server, db
from pool_policy import scope
from planner_core import Request, schedule
from plan_solver import Worker


def key(j, count):
    # Group repeated seeds/trials in one workspace, retaining stage and GPU class.
    name = re.sub(r'(?i)\b(seed|trial|rep|fold)[-_ =]*\d+',r'\1',j.name)
    return j.queue, j.cwd, name, count, j.gpu_type


def size(j):
    if j.cpu_only:
        return 0
    if j.placement_mode=="auto":
        return j.gpu_count or 0
    return len(j.gpu_list()) if (j.assigned_gpus or j.gpus or "").lower()!="all" else 0


def predict(elapsed, progress, history):
    current,total = progress
    if total and current and 0<current<total and elapsed>=30:
        return math.ceil(elapsed*(total-current)/current), "progress"
    samples = [x-elapsed for x in history if x>elapsed]
    if samples:
        return math.ceil(median(samples)), "history" if len(samples)>=3 else "low"
    return 0,"unknown"


def job_hosts(job, fleet):
    from scheduler import parse_name_set
    allowed = scope(job)
    denied = parse_name_set(job.excluded_servers)
    count = size(job)
    hosts = {}
    for name, cards in fleet.items():
        if (allowed and name not in allowed) or name in denied:
            continue
        if job.placement_mode!="auto":
            if name!=(job.requested_server or job.server_name):
                continue
            raw = job.requested_gpus or job.gpus or ""
            ids = set(cards) if raw.lower()=="all" else set(job.requested_gpu_list())
            count = len(ids)
            if ids and ids.issubset(cards):
                hosts[name] = ids
            continue
        kinds = [t for t in (job.gpu_type or "").lower().split("|") if t]
        ids = {i for i,g in cards.items() if (not kinds or any(t in g["name"].lower() for t in kinds))
               and g["mem_total"]-g.get("resident_memory_mb",0)>=(job.min_gpu_memory_mb or 0)}
        if len(ids)>=count:
            hosts[name] = ids
    return count,hosts


def runtime_bound(j):
    declared = re.search(r"(?m)^gpuq_runtime_bound_s=([1-9][0-9]{0,6})$",j.notes or "")
    return int(declared[1]) if declared else 0


def limit_keys(j):
    return ("queue/"+(j.queue or "default"), "io/"+(j.io_resource or "").strip())


def detail(plan, jobs, free, fleet, releases, running, demand, mode, queued_total, trigger):
    def usage(t):
        slots = {h:set(indices) for h,indices in free.items()}
        for h,times in releases.items():
            slots[h].update(i for i,eta in times.items() if eta<=t)
        for j in jobs:
            if j.id not in plan.forecast:
                continue
            h,ids,start = plan.forecast[j.id]
            if start is not None and start<=t and (not j.duration or start+j.duration>t):
                slots[h].difference_update(ids)
        return {h:len(ids) for h,ids in slots.items()}
    soon,later = usage(900),usage(3600)
    hosts = [dict(server=h, total=len(cards), free=len(free[h]), in15=soon[h], in60=later[h],
                  reserved=sum(1 for host,i in plan.guards if host==h)) for h,cards in fleet.items()]
    rows = []
    for j in jobs:
        h,ids,eta = plan.forecast.get(j.id,("",[],None))
        action = ("backfill" if j.id in plan.deadlines else "place" if j.id in plan.placements
                  else "reserve" if j.id in plan.reservations else "wait")
        reason = j.reason or plan.wait_reasons.get(j.id,"")
        if not reason and action=="wait":
            counts = [len(ids.intersection(free.get(name,()))) for name,ids in j.hosts.items()]
            reason = ("scheduled" if j.delay else
                      "split" if max(counts,default=0)<j.count<=sum(counts) else
                      "capacity")
        rows.append(dict(id=j.id,name=j.name,count=j.count,server=h,gpus=ids,eta_s=eta,
                         duration_s=j.duration or None,confidence=j.confidence,action=action,
                         reason=reason,wait_s=j.age,candidates=list(j.hosts),deadline_s=plan.deadlines.get(j.id)))
    def stats(placement):
        remain = {h:set(g) for h,g in free.items()}
        for h,g in placement.values():
            remain[h].difference_update(g)
        from planner_core import fragmentation
        return dict(gpus=sum(len(g) for h,g in placement.values()), jobs=len(placement),
                    groups4=sum(len(c)//4 for c in remain.values()),fragmentation=fragmentation(remain,demand))
    return dict(mode=mode,engine=plan.engine,elapsed_ms=plan.elapsed_ms,trigger=trigger,
                fallback_reason=plan.fallback_reason,candidate_count=plan.candidate_count,
                solver_candidates=plan.solver_candidates,
                at=dt.datetime.utcnow().isoformat()+"Z",queued=queued_total,hosts=hosts,jobs=rows,running=running,
                baseline=stats(plan.baseline),proposal=stats(plan.placements))


def unavailable_hosts(inventory, snapshots, fleet, unverified):
    """Keep stale telemetry out of the planner while retaining a display-only topology."""
    names = {s["server"] for s in snapshots}.union(unverified).difference(fleet)
    if not names:
        return []
    configured = {name:(count or 0,seen) for name,count,seen in
                  db.session.query(Server.name,Server.gpu_count,Server.last_seen).filter(Server.name.in_(names))}
    samples = {s["server"]:s for s in snapshots}
    previous = {s["server"]:s for s in inventory.dashboard_samples()} if hasattr(inventory,"dashboard_samples") else {}
    display = []
    for name in sorted(names):
        sample = samples.get(name,{})
        status = ("offline" if sample.get("status")!="online" else
                  "stale" if sample.get("stale") else "disabled")
        count,seen = configured.get(name,(0,None))
        cards = sample.get("gpus") or previous.get(name,{}).get("gpus") or []
        indices = {g["gpu_index"] for g in cards} or set(range(count))
        indices.update(unverified.get(name,()))
        display.append(dict(server=name,status=status,indices=sorted(indices),available=[],
                            models=sorted({g.get("name") or "GPU" for g in cards}),
                            last_seen=seen.isoformat()+"Z" if seen else None,
                            total=len(indices),free=0,in15=0,in60=0,reserved=0))
    return display


class ScheduleFrames:
    """Recent changes in assignments, not every poll or ETA tick. Process-local only."""
    def __init__(self, capacity=80):
        self.lock = Lock()
        self.frames = deque(maxlen=capacity)
        self.signature = None
        self.latest = None

    def publish(self, report, fleet, free, running_ids, baseline, queue=(), unavailable=()):
        # Project only the identifiers required to draw this exact decision.
        # Never save raw GPU telemetry, processes, commands or log paths.
        hosts = []
        for host in report["hosts"]:
            name = host["server"]
            cards = fleet[name]
            models = sorted({g.get("name") or "GPU" for g in cards.values()})
            hosts.append(dict(host, status="online",indices=sorted(cards), available=sorted(free[name]), models=models))
        hosts.extend(unavailable)
        hosts.sort(key=lambda h:h["server"])
        offline = {h["server"] for h in unavailable if h["status"]!="disabled"}
        running = [dict(j,gpus=running_ids.get(j["id"],[]),
                        action="unverified" if j["server"] in offline else "running") for j in report["running"]]
        jobs = [dict(j,best_fit=baseline.get(j["id"])) for j in report["jobs"]]
        # The UI can also locate jobs beyond the solver window. Keep the
        # bounded history small and never imply candidate hosts for these.
        planned = {j["id"] for j in jobs}
        for job in queue:
            if job.id not in planned:
                jobs.append(dict(id=job.id, name=job.name, count=size(job), action="wait",
                                 server="", gpus=[], eta_s=None, reason="window"))
                if len(jobs)>=512:
                    break
        frame = {k:report[k] for k in ("at","engine","elapsed_ms","mode","trigger","queued","proposal","baseline")}
        frame.update({k:report[k] for k in ("paused_count","fallback_reason","candidate_count","solver_candidates") if k in report})
        frame.update(hosts=hosts,running=running,jobs=jobs)
        signature = (frame["mode"],frame["queued"],frame.get("paused_count"),frame.get("fallback_reason"),
                     [(h["server"],h["status"],h["indices"],h["available"]) for h in hosts],
                     [(j["id"],j["server"],j["gpus"],j["action"],j.get("reason"),j.get("candidates"))
                      for j in jobs+running])
        with self.lock:
            if self.signature!=signature:
                self.frames.append(frame)
                self.signature = signature
            self.latest = frame

    def read(self, history=False):
        with self.lock:
            if not self.latest:
                return {"count":0,"frames":[]}
            # The last state has live ETA values; past entries retain their original time.
            frames = list(self.frames)[:-1] if history else []
            return {"count":len(self.frames),"frames":[*frames,self.latest]}


class Planner:
    def __init__(self, mode):
        self.mode = self.default_mode = mode
        self.worker = Worker()
        self.report = {}
        self.frames = ScheduleFrames()
        self.comparisons = deque(maxlen=120)
        self.samples = {}
        self.frequencies = {}
        self.expiry = 0
        self.last_report = 0
        self.recently_running = {}
        self.holds = {}

    def history(self, instant):
        if time.monotonic()<self.expiry:
            return
        samples = defaultdict(list)
        frequencies = defaultdict(Counter)
        history = Job.query.options(lazyload(Job.tags)).filter(
            Job.started_at>=instant-dt.timedelta(days=14),Job.cpu_only==False
        ).order_by(Job.id.desc()).limit(1500)
        for j in history:
            n = size(j)
            if not n:
                continue
            if j.assigned_server:
                frequencies[j.assigned_server][n]+=1
            if j.status=="completed" and j.finished_at:
                seconds = (j.finished_at-j.started_at).total_seconds()
                if seconds>=5:
                    samples[key(j,n)].append(seconds)
        self.samples,self.frequencies = samples,frequencies
        self.expiry = time.monotonic()+300

    def evaluate(self, scheduler, queue, instant, protected, handoff=None):
        from api.settings import load_settings
        from scheduler import admission_policy_from_settings
        from workflow import Run,Stage
        from progress_grid import measurement
        from config import DATA_DIR
        try:
            mode = (DATA_DIR/"planner-mode").read_text().strip()
            self.mode = mode if mode in ("legacy","shadow","active") else self.default_mode
        except OSError:
            self.mode = self.default_mode
        if self.mode=="legacy":
            self.report = {"mode":"legacy","engine":"best-fit","jobs":[],"hosts":[]}
            return None
        if not queue:
            self.holds.clear()
        if not queue and self.mode==self.report.get("mode") and not self.report.get("queued") and time.monotonic()-self.last_report<15:
            return None
        self.history(instant)
        settings = load_settings()
        limits = {kind+"/"+k:int(v) for kind,setting in (("queue","queue_max_running"),("io","io_resource_limits"))
                  for k,v in (settings.get(setting) or {}).items() if v}
        snapshots = scheduler.inventory.snapshot()
        fleet = {s["server"]:{g["gpu_index"]:g for g in s["gpus"]} for s in snapshots
                 if s["status"]=="online" and not s.get("stale") and s.get("schedule_enabled",True)}
        leases = {(l.server_name,l.gpu_index):l.job_id for l in ResourceLease.query.all()}
        streak = admission_policy_from_settings(scheduler.app)["streak"]
        free = {h:{i for i,g in cards.items() if g.get("schedulable") and (h,i) not in leases
                   and scheduler.inventory.idle_streak(h,[i])>=streak} for h,cards in fleet.items()}
        if handoff:
            h,clean,metrics = handoff
            if h in fleet:
                for i in clean:
                    fleet[h][i] = metrics[i]
                    free[h].add(i)
        active = Job.query.options(lazyload(Job.tags)).filter_by(status="running").all()
        releases = {h:{} for h in fleet}
        # An early finish can precede both inventory refresh and idle streak.
        # Retain a short forecast across that gap, never count these cards as free.
        self.recently_running = {card:seen for card,seen in self.recently_running.items()
                                 if time.monotonic()-seen<45}
        for (host,i),seen in self.recently_running.items():
            if host in fleet and i in fleet[host] and (host,i) not in leases and i not in free[host]:
                if fleet[host][i].get("availability") in ("reserved","busy_gpuq","available"):
                    releases[host][i] = 45
        running = []
        running_ids = {}
        unverified = defaultdict(set)
        tracked = [j.id for j in active if not j.cpu_only]
        from sqlalchemy.orm import defer
        stages = {s.job_id:s for s in Stage.query.options(defer(Stage.results)).filter(
            Stage.job_id.in_(tracked))} if tracked else {}
        upcoming = defaultdict(Counter)
        for j in active:
            for k in limit_keys(j):
                if k in limits:
                    limits[k]-=1
            host = j.assigned_server or j.server_name
            if j.cpu_only:
                continue
            if host not in fleet:
                running_ids[j.id] = j.gpu_list()
                unverified[host].update(running_ids[j.id])
                running.append(dict(id=j.id,name=j.name,server=host,eta_s=None,confidence="unknown"))
                continue
            stage = stages.get(j.id)
            elapsed = max(0,(instant-j.started_at).total_seconds()) if j.started_at else 0
            progress = (j.progress_current,j.progress_total)
            if stage:
                run = db.session.get(Run,stage.run_id)
                specs = run.plan.get("stages",{})
                rule = specs.get(stage.name,{}).get("progress",{})
                if rule:
                    # Load one summary, not every point of every active event stream.
                    from sqlalchemy import LargeBinary, cast
                    from workflow import LedgerResults
                    cache = scheduler.app.extensions.setdefault("ledger_results",LedgerResults())
                    raw = db.session.query(cast(Stage.results,LargeBinary)).filter_by(id=stage.id).scalar()
                    m = measurement(stage,j,rule,cache.compact(raw))
                    if m["total"] and m["current"] is not None:
                        progress = m["current"],m["total"]
            eta,source = predict(elapsed,progress,self.samples.get(key(j,size(j)),[]))
            bound = runtime_bound(j)
            if bound>elapsed:
                eta,source = math.ceil(bound-elapsed),"bound"
            if stage and 0<eta<=900:
                for spec in specs.values():
                    if stage.name in spec.get("needs",[]) and spec.get("when")!="manual":
                        for name in spec.get("allowed_servers",run.plan.get("scope",{}).get("allowed_servers",[])):
                            upcoming[name][spec.get("resources",{}).get("gpu_count",1)]+=1
            running_ids[j.id] = j.gpu_list()
            for i in running_ids[j.id]:
                free[host].discard(i)
                self.recently_running[host,i] = time.monotonic()
                if eta and leases.get((host,i))==j.id and i in fleet[host]:
                    releases[host][i] = eta
            running.append(dict(id=j.id,name=j.name,server=host,eta_s=eta or None,confidence=source))
        requests = []
        queued = [j for j in queue if not j.cpu_only and not j.is_paused()]
        # Keep late jobs from blocking the look-ahead window.
        ordered = sorted(queued,key=lambda j:(max(j.scheduled_after or j.created_at,
            j.created_at+dt.timedelta(seconds=j.launch_hold_s or 0))>instant))
        # Include bounded holds and aged gangs even when many single-card
        # requests fill the window. Keep the relative priority of admitted rows.
        valuable = set(protected.values()) | set(self.holds)
        for job in ordered:
            if size(job)>=2 and instant-max(job.scheduled_after or job.created_at,
                    job.created_at+dt.timedelta(seconds=job.launch_hold_s or 0))>=dt.timedelta(minutes=30):
                valuable.add(job.id)
        if len(ordered)>48 and valuable:
            chosen = sorted(ordered,key=lambda j:(j.id not in protected.values(),j.id not in valuable))[:8]
            ids = {j.id for j in chosen}
            ids.update([j.id for j in ordered if j.id not in ids][:48-len(ids)])
            ordered.sort(key=lambda j:j.id not in ids)
        for j in ordered[:48]:
            n,hosts = job_hosts(j,fleet)
            if not n:
                continue
            for h,ids in hosts.items():
                ids.difference_update({i for i in ids & free[h] if fleet[h][i]["mem_total"]-
                                       fleet[h][i].get("mem_used",0)<(j.min_gpu_memory_mb or 0)})
            ready = max(j.scheduled_after or j.created_at,j.created_at+dt.timedelta(seconds=j.launch_hold_s or 0))
            age = math.floor((instant-ready).total_seconds())
            duration,confidence = predict(0,(0,0),self.samples.get(key(j,n),[]))
            bound = runtime_bound(j)
            keys = tuple(k for k in limit_keys(j) if k in limits)
            reason = ("limit" if any(limits[k]<=0 for k in keys) else
                      "preparing" if j.preparation_status in ("migrating","failed") else
                      "scope" if not hosts else "")
            requests.append(Request(j.id,n,hosts,max(0,-age),max(0,age),j.require_contiguous,
                                    bound or duration,bound,keys,j.priority or 0,reason,
                                    "bound" if bound else confidence,j.name))
        demand = {}
        for h,cards in fleet.items():
            hist = self.frequencies.get(h,{})
            demand[h] = {k:10+int(40*hist.get(k,0)/max(1,sum(hist.values())))+
                          30*min(5,upcoming[h][k]+sum(j.count==k and h in j.hosts and j.delay<=900
                                                    for j in requests if not j.reason))
                         for k in (2,4,8) if k<=len(cards)}
        # Tests that exercise a single manual tick do not own a long-lived worker.
        solver = self.worker if self.worker.proc or scheduler._thread else None
        # Honour an imminent reserved gang when it finally fits. Ordinary
        # ageing reservations still use the existing bounded hold and cooldown.
        protected = dict(protected)
        for req in requests:
            prior = self.holds.get(req.id)
            if prior and not req.delay and not req.reason:
                host,ids,expiry = prior
                if expiry>=time.monotonic() and set(ids)<=free.get(host,set()) and set(ids)<=req.hosts.get(host,set()):
                    protected.setdefault(host,req.id)
        plan = schedule(requests,free,releases,demand,limits,solver,protected)
        if self.mode=="active" and not handoff and plan.reservations:
            # A short forecast hold must not block unrelated jobs for an unusable target.
            by_id = {j.id:j for j in queued}
            retry = False
            for req in requests:
                if req.id not in plan.reservations or req.id in plan.placements:
                    continue
                host,_,_ = plan.reservations[req.id]
                job = by_id[req.id]
                try:
                    ok = scheduler._prepare_reservation(job,host)
                except Exception:
                    ok = False
                if not ok:
                    req.reason = "preparing"
                    retry = True
            if retry:
                plan = schedule(requests,free,releases,demand,limits,solver,protected)
        self.holds = {k:(h,ids,time.monotonic()+eta+45) for k,(h,ids,eta) in plan.reservations.items()
                      if eta and k not in plan.placements}
        self.last_report = time.monotonic()
        report = detail(plan,requests,free,fleet,releases,running,demand,self.mode,len(queued),
                        "handoff" if handoff else "tick")
        if requests:
            self.comparisons.append({k:report[k] for k in ("at","trigger","engine","baseline","proposal","elapsed_ms")})
        report["comparisons"] = list(self.comparisons)[-12:]
        report["worker_ready"] = self.worker.ready
        self.report = report
        try:
            report["paused_count"] = db.session.query(Job.id).filter_by(status="queued",cpu_only=False,paused=True).count()
            unavailable = unavailable_hosts(scheduler.inventory,snapshots,fleet,unverified)
            self.frames.publish(report,fleet,free,running_ids,plan.baseline,ordered,unavailable)
            from operations import record_plan
            record_plan(self.frames.read()["frames"][0])
        except Exception:
            scheduler.app.logger.exception("Could not publish scheduling visualization")
        return plan if self.mode=="active" else None
