"""Persistent experiment stages over the existing GPUQ job queue."""
import hashlib
import itertools
import json
import math
import re
import shlex
from pathlib import PurePosixPath, Path
from ledger_status import execution_state, evaluation_audit, mark_current
from experiment_identity import stage_identity
from native_board import group_key, stage_dir, legacy_events
from tb_results import AttemptReader, TensorBoardMonitor, accumulator, read_scalars, scalar_result
from string import Formatter

from flask import Blueprint, current_app, jsonify, request, Response
from sqlalchemy.exc import IntegrityError, OperationalError
from paramiko.ssh_exception import SSHException
import autopilot
import tempfile
import os
from collections import Counter
from threading import Lock
from models import Job, Server, db
from progress_grid import axis_names, build_grid, measurement, validate_progress
from portability import resolve_server_path
from config import MODE
from ssh_manager import ssh_manager

bp = Blueprint("workflow", __name__, url_prefix="/api/v2")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,79}\Z")
SUCCESS = {"completed", "completed_with_warnings"}
FINAL = {"failed", "lost", "canceled"}


class Run(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(160), unique=True, nullable=False)
    digest = db.Column(db.String(64), nullable=False)
    plan = db.Column(db.JSON, nullable=False)


class Stage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, db.ForeignKey("run.id"), index=True, nullable=False)
    variant = db.Column(db.Integer, nullable=False)
    name = db.Column(db.String(80), nullable=False)
    params = db.Column(db.JSON, nullable=False)
    state = db.Column(db.String(32), default="pending")
    job_id = db.Column(db.Integer, index=True)
    attempts = db.Column(db.JSON, default=list)
    artifacts = db.Column(db.JSON, default=dict)
    results = db.Column(db.JSON, default=dict)
    message = db.Column(db.Text, default="")
    __table_args__ = (db.UniqueConstraint("run_id", "variant", "name"),)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def scope_names(value, known):
    require(isinstance(value, list) and value and all(isinstance(x,str) for x in value),
            "scope.allowed_servers must be a nonempty list")
    require(set(value) <= known, "unknown or out-of-scope host")
    return sorted(set(value))


def validate(plan):
    require(isinstance(plan,dict), "expected a JSON manifest")
    require("snapshot" not in plan,"use the import endpoint for external snapshots")
    for key in ("project", "experiment", "workspace"):
        require(isinstance(plan.get(key),str) and plan[key].strip(), f"{key} is required")
    require(plan["workspace"].startswith("/"), "workspace must be an absolute project directory")
    hosts = scope_names(plan.get("scope",{}).get("allowed_servers"), {s.name for s in Server.query.all()})
    require(isinstance(plan.get("protocol","default"),str) and plan.get("protocol","default").strip(),"protocol must be a nonempty string")
    require(plan.get("conda_policy","existing") in ("existing","auto_migrate","none"), "invalid conda_policy")
    imports = plan.get("verify_imports","")
    require(isinstance(imports,str) and (not imports or (plan.get("environment") and plan.get("conda_policy")!="none" and
            all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*",name.strip()) for name in imports.split(",")))),
            "verify_imports requires a managed environment and comma-separated module names")
    if plan.get("environment"):
        require(plan.get("conda_source_server") in {s.name for s in Server.query.all()}, "conda_source_server required")
    require(type(plan.get("priority",0)) is int and type(plan.get("shared_workspace",False)) is bool, "invalid priority or shared_workspace")
    matrix = plan.get("matrix", {})
    require(isinstance(matrix,dict) and all(NAME.fullmatch(k) and k != "output_dir" and isinstance(v,list) and v
            and all(isinstance(x,(str,int,float,bool)) for x in v) for k,v in matrix.items()), "invalid matrix")
    require(math.prod(len(v) for v in matrix.values()) <= 1000,"matrix exceeds 1000 combinations")
    stages = plan.get("stages")
    require(isinstance(stages,dict) and 0 < len(stages) <= 32, "expected 1 to 32 stages")
    deps = {}
    for name,spec in stages.items():
        require(NAME.fullmatch(name) and isinstance(spec,dict), "invalid stage")
        require(spec.get("when","auto") in ("auto","manual","checkpoint"), "invalid stage trigger")
        scope_names(spec.get("allowed_servers",hosts),set(hosts))
        needs = spec.get("needs",[])
        require(isinstance(needs,list) and all(isinstance(n,str) and n in stages for n in needs), "unknown dependency")
        deps[name] = set(needs)
        resources = spec.get("resources",{})
        require(isinstance(resources,dict) and not set(resources)-{"gpu_count","service","gpu_types","min_free_memory_mib","runtime_bound_s"},
                "resources accepts gpu_count, gpu_types, min_free_memory_mib, runtime_bound_s and service")
        bound = resources.get("runtime_bound_s",0)
        require(type(bound) is int and 0<=bound<=9999999, "invalid runtime_bound_s")
        n = resources.get("gpu_count",1)
        require(type(n) is int and n>=0, "gpu_count must be nonnegative")
        if "service" in resources:
            from api.settings import load_settings
            require(resources["service"] in load_settings().get("io_resource_limits",{}),"configure a concurrency limit for the named service")
        types = resources.get("gpu_types",[])
        require(isinstance(types,list) and all(isinstance(t,str) and t.strip() and '|' not in t for t in types), "invalid gpu_types")
        mem = resources.get("min_free_memory_mib",0)
        require(type(mem) is int and mem>=0,"invalid min_free_memory_mib")
        require(isinstance(spec.get("command"),str) and spec["command"].strip(), "missing stage command")
        outputs = spec.get("outputs",{})
        require(isinstance(outputs,dict),"invalid outputs")
        for k,v in outputs.items():
            require(NAME.fullmatch(k) and isinstance(v,str) and v not in ('','.') and
                    not PurePosixPath(v).is_absolute() and '..' not in PurePosixPath(v).parts, "invalid relative output")
        inputs = spec.get("inputs",{})
        require(isinstance(inputs,dict),"invalid inputs")
        for k,ref in inputs.items():
            upstream, sep, output = ref.partition(".")
            require(NAME.fullmatch(k) and sep and upstream in needs and output in stages[upstream].get("outputs",{}), "unknown input")
        fields = set(matrix) | {"output_dir"} | {"inputs."+k for k in inputs}
        for _,key,fmt,conversion in Formatter().parse(spec["command"]):
            require(key is None or key in fields and not fmt and not conversion, "unknown command template field")
        for metric,rule in spec.get("metrics",{}).items():
            require(isinstance(rule,dict) and rule.get("from") in outputs and isinstance(rule.get("json_pointer"),str),
                    f"invalid metric {metric}")
        if "result" in spec:
            require(spec["result"] in outputs,"result must refer to a declared output")
    stage_identity(plan, {key:values[0] for key,values in matrix.items()})
    validate_progress(plan)
    automation = any(stage.get("when")=="checkpoint" or "condition" in stage or "retry" in stage
                     for stage in stages.values())
    require(not automation or "autopilot" in plan, "stage automation requires top-level autopilot")
    autopilot.validate_rules(plan, require, finite)
    while deps:
        ready = {n for n,v in deps.items() if not v}
        require(ready,"cyclic stage dependencies")
        deps = {n:v-ready for n,v in deps.items() if n not in ready}
    return [dict(zip(matrix,values)) for values in itertools.product(*matrix.values())]


def checked_result(raw):
    require(isinstance(raw,dict),"expected result object")
    metrics,series = raw.get("metrics",{}),raw.get("series",{})
    require(isinstance(metrics,dict) and all(finite(v) for v in metrics.values()), "metrics must be finite numbers")
    require(isinstance(series,dict) and len(series)<=100, "invalid series")
    for points in series.values():
        require(isinstance(points,list) and len(points)<=50000 and
                all(isinstance(p,list) and len(p)==2 and all(finite(x) for x in p) for p in points),
                "series points must be finite [step,value] pairs")
    return {"metrics":metrics,"series":series}


def new_job(run, stage, upstream):
    plan = run.plan
    spec = plan["stages"][stage.name]
    scope = set(spec.get("allowed_servers",plan["scope"]["allowed_servers"]))
    out = f"{plan['workspace'].rstrip('/')}/.gpuq-v2/results/{stage.id}/{len(stage.attempts or [])+1}"
    substitutions = {**stage.params,"output_dir":out}
    sources = {}
    for key, ref in spec.get("inputs",{}).items():
        parent,artifact = ref.split(".")
        item = upstream[parent].artifacts[artifact]
        sources[key] = {**item, "origin": ref, "job_id": upstream[parent].job_id}
        substitutions["inputs."+key] = item["path"]
        if not plan.get("shared_workspace",False):
            scope &= {item["server"]}
    resume = (stage.attempts or [{}])[-1].get("resume") if "autopilot" in plan else None
    if resume and not plan.get("shared_workspace",False):
        scope &= {resume["server"]}
    if not scope:
        stage.state,stage.message = "blocked","上游产物仅在允许范围之外的机器上可读"
        return
    command = "".join(literal + (shlex.quote(str(substitutions[k])) if k is not None else "")
                      for literal,k,_,_ in Formatter().parse(spec["command"]))
    res = spec.get("resources",{})
    count = res.get("gpu_count",1)
    probes = ["test -r "+shlex.quote(substitutions["inputs."+k]) for k in spec.get("inputs",{})]
    if resume:
        probes += ["test -s "+shlex.quote(resume["path"]),
                   "export GPUQ_RESUME_FROM="+shlex.quote(resume["path"])]
        sources["$resume"] = dict(resume,job_id=stage.attempts[-1]["job_id"])
    logdir = out + "/tensorboard"
    command = " && ".join([*probes, "mkdir -p -- "+shlex.quote(logdir),
                            "export TENSORBOARD_LOG_DIR="+shlex.quote(logdir), command])
    identity = stage_identity(plan, stage.params)
    job = Job(name=f"{identity['setting']} · {stage.name}", cwd=plan["workspace"],command=command,
              server_name="",placement_mode="auto",allowed_servers=json.dumps(sorted(scope)),cpu_only=count==0,
              io_resource=res.get("service",plan.get("io_resource","")),gpu_count=count,gpu_type="|".join(res.get("gpu_types",[])),min_gpu_memory_mb=res.get("min_free_memory_mib",0),
              verify_imports=plan.get("verify_imports",""),conda_env=plan.get("environment",""),conda_source_server=plan.get("conda_source_server",""),
              conda_policy=plan.get("conda_policy","existing") if plan.get("environment") else "none",
              notes="gpuq_runtime_bound_s="+str(res["runtime_bound_s"]) if res.get("runtime_bound_s") else "",
              priority=plan.get("priority",0),queue=plan["project"])
    db.session.add(job)
    db.session.flush()
    stage.job_id,stage.state,stage.message = job.id,"queued",""
    stage.attempts = [*(stage.attempts or []),{"job_id":job.id,"output_dir":out,"tensorboard_logdir":logdir,"inputs":sources}]


def collect(stage, spec, job, folder=None):
    server = Server.query.filter_by(name=job.assigned_server or job.server_name).one()
    out = stage.attempts[-1]["output_dir"]
    artifacts, docs = {}, {}
    json_outputs = {rule["from"] for rule in spec.get("metrics",{}).values()} | {spec.get("result")}
    for name,file in spec.get("outputs",{}).items():
        path = out+"/"+file
        remote = resolve_server_path(server,path)
        if name in json_outputs:
            code,raw,_ = ssh_manager.execute(server,"head -c 8388609 -- "+shlex.quote(remote),timeout=20)
            require(code==0 and len(raw.encode())<=8388608,f"结果缺失或过大: {file}")
            docs[name] = json.loads(raw)
        else:
            code,_,_ = ssh_manager.execute(server,"test -f "+shlex.quote(remote),timeout=15)
            require(code==0, f"缺少产物: {file}")
        artifacts[name]={"path":path,"server":server.name}
    result = checked_result(docs[spec["result"]]) if spec.get("result") else checked_result({})
    for name,rule in spec.get("metrics",{}).items():
        value = docs[rule["from"]]
        for key in rule["json_pointer"].split("/")[1:]:
            value = value[int(key)] if isinstance(value,list) else value[key.replace("~1","/").replace("~0","~")]
        require(finite(value), f"缺少数值指标: {name}")
        result["metrics"][name] = value
    for kind in ("metrics","series"):
        result[kind] = {**(stage.results or {}).get(kind, {}), **result[kind]}
    stage.results,stage.artifacts,stage.state = result,artifacts,"completed"
    stage.message = ""
    if folder is None:
        run = db.session.get(Run, stage.run_id)
        folder = stage_dir(run, stage) / f"attempt-{len(stage.attempts)}"
    if not any(folder.rglob("events.out.tfevents.*")):
        summary = {"metrics": result["metrics"], "series": dict(result["series"])}
        if stage.job_id:
            for point in Scalar.query.filter_by(job_id=stage.job_id).order_by(Scalar.step):
                if point.name not in result["series"]:
                    summary["series"].setdefault(point.name, []).append([point.step,point.value])
        legacy_events(folder, summary)


def collect_events(stage, run, job, final):
    attempt = stage.attempts[-1] if stage.attempts else {}
    logdir = attempt.get("tensorboard_logdir")
    if not logdir:
        return True
    server = Server.query.filter_by(name=job.assigned_server or job.server_name).one()
    monitor = current_app.extensions.get("tensorboard_monitor")
    if monitor is None:
        monitor = current_app.extensions["tensorboard_monitor"] = TensorBoardMonitor()
    dest = stage_dir(run, stage) / f"attempt-{len(stage.attempts)}"
    result, finished = monitor.poll(job.id, ssh_manager, server, resolve_server_path(server, logdir), dest, final)
    if result is not None and stage.results != result:
        if not result.get("metrics") and not result.get("series") and (
                (stage.results or {}).get("metrics") or (stage.results or {}).get("series")):
            raise OSError("未读取到已采集的 TensorBoard 数据，保留原结果并重试")
        stage.results = result
    return finished


def reconcile():
    """Single scheduler writer. Creating a job and binding it to its stage is one commit."""
    # Archived external reports can contain millions of stages. Their states
    # are display-only, so only search the indexed IDs of native runs.
    native = [e["id"] for _,live,_ in run_catalog().values() for e in live if not e["source"]]
    active = []
    for start in range(0,len(native),500):
        active.extend(Stage.query.filter(Stage.run_id.in_(native[start:start+500]),
            Stage.state.in_(["pending","queued","running","paused","verifying"])).all())
    busy = Counter()
    checks = {}
    # Observe the entire previous wave before deciding to release new work.
    for stage in sorted(active,key=lambda s:(s.job_id is None,s.id)):
        run = db.session.get(Run,stage.run_id)
        if stage.job_id:
            job = db.session.get(Job,stage.job_id)
            if job and (job.status=="running" or job.status in SUCCESS):
                read_scalar_log(stage,job)
            if not job:
                stage.state,stage.message = "lost","作业已删除"
            elif job.status in SUCCESS:
                try:
                    if collect_events(stage, run, job, True):
                        collect(stage,run.plan["stages"][stage.name],job)
                    else:
                        stage.state, stage.message = "verifying", "正在汇集 TensorBoard 输出"
                except (SSHException,EOFError,OSError) as exc:
                    stage.state,stage.message="verifying",str(exc)
                except (ValueError,KeyError,TypeError,IndexError) as exc:
                    stage.state,stage.message = "invalid",str(exc)
            else:
                paused=job.status=="queued" and job.is_paused()
                stage.state,stage.message = ("paused" if paused else job.status),job.last_error or ""
                if job.status == "running":
                    try:
                        collect_events(stage, run, job, False)
                    except Exception as exc:
                        stage.message = "TensorBoard 读取待重试：" + str(exc)
                elif job.status in FINAL and job.started_at and (job.assigned_server or job.server_name):
                    try:
                        if not collect_events(stage, run, job, True):
                            stage.state = "verifying"
                    except OSError as exc:
                        current_app.extensions["tensorboard_monitor"].discard(job.id)
                        stage.message = (stage.message + " · " if stage.message else "") + str(exc)
            if job and "autopilot" in run.plan:
                autopilot.consider_retry(run,stage,job)
            if stage.state in ("running","queued","paused","verifying"):
                busy[stage.run_id]+=1
            continue
        spec=run.plan["stages"][stage.name]
        needs=spec.get("needs",[])
        parents = {s.name:s for s in Stage.query.filter_by(run_id=run.id,variant=stage.variant).filter(Stage.name.in_(needs)).all()} if needs else {}
        if any(p.state=="not_applicable" for p in parents.values()):
            stage.state,stage.message="not_applicable","上游条件未满足"
            continue
        automated="autopilot" in run.plan
        if automated and (reason:=autopilot.admission(run,busy[run.id])):
            stage.message=reason
            continue
        if automated and spec.get("when")=="checkpoint":
            parents=autopilot.checkpoint_sources(spec,parents,run.plan,Job,checks)
            if parents is None:
                stage.message="等待上游检查点及 .ready 标记"
                continue
        elif not all(parents[n].state=="completed" for n in needs):
            stage.message="等待上游："+"、".join(f"{name} ({parent.state})" for name,parent in parents.items() if parent.state!="completed")
            continue
        if automated and (rule:=spec.get("condition")):
            value=stage_results(parents[rule["stage"]],False).get("metrics",{}).get(rule["metric"])
            if not finite(value):
                stage.state,stage.message="blocked","条件所需的上游指标缺失："+rule["metric"]
                continue
            if not autopilot.OPS[rule["op"]](value,rule["value"]):
                stage.state,stage.message="not_applicable",f"分支条件未满足：{rule['metric']} = {value}"
                continue
        new_job(run,stage,parents)
        if stage.job_id:
            busy[run.id]+=1
    db.session.commit()


class LedgerResults:
    """Keep only scalar summaries and last curve samples, never entire series."""
    def __init__(self):
        self.lock = Lock()
        self.values = {}

    def compact(self, raw):
        if not raw:
            return {}
        if len(raw) < 16384:
            return json.loads(raw) or {}
        key = hashlib.sha256(raw).digest()
        with self.lock:
            cached = self.values.get(key)
        if cached is not None:
            return cached
        summary = json.loads(raw) or {}
        if summary.get("series"):
            summary["series"] = {name: points[-1:] for name,points in summary["series"].items()}
        if len(json.dumps(summary)) <= 32768:
            with self.lock:
                if len(self.values) >= 512:
                    self.values.pop(next(iter(self.values)))
                self.values[key] = summary
        return summary


def ledger_records(records):
    """Batch stage, job and explicit metric lookups for the requested runs."""
    from collections import defaultdict
    from sqlalchemy import LargeBinary, cast, func, and_
    from sqlalchemy.orm import Load
    cache = current_app.extensions.setdefault("ledger_results", LedgerResults())
    data = []
    for offset in range(0, len(records), 100):
        batch = records[offset:offset+100]
        pairs = defaultdict(list)
        query = db.session.query(Stage,Job,cast(Stage.results,LargeBinary)).options(
            Load(Stage).defer(Stage.results),
            Load(Job).lazyload(Job.tags),
            Load(Job).load_only(Job.status,Job.paused,Job.scheduled_after,Job.notes,Job.assigned_server,Job.progress_observed,Job.progress_current,Job.progress_total)
        ).outerjoin(Job, Stage.job_id == Job.id).filter(Stage.run_id.in_([r.id for r in batch]))
        job_ids = set()
        for stage, job, raw in query.order_by(Stage.id).yield_per(64):
            pairs[stage.run_id].append((stage,job,cache.compact(raw)))
            if stage.job_id:
                job_ids.add(stage.job_id)
        uploaded = defaultdict(dict)
        ids = list(job_ids)
        for start in range(0,len(ids),500):
            latest = db.session.query(Scalar.job_id,Scalar.name,func.max(Scalar.step).label("step")).filter(
                Scalar.job_id.in_(ids[start:start+500])).group_by(Scalar.job_id,Scalar.name).subquery()
            for point in Scalar.query.join(latest, and_(Scalar.job_id==latest.c.job_id,
                    Scalar.name==latest.c.name,Scalar.step==latest.c.step)).order_by(Scalar.step):
                uploaded[point.job_id][point.name] = {point.step: point.value}
        data.extend(encoded(r,False,pairs[r.id],uploaded) for r in batch)
    return data


def stage_results(stage, full):
    """Merge writer metrics with the current attempt's explicit scalar samples."""
    from sqlalchemy import func, and_
    results = dict(stage.results or {})
    if not stage.job_id:
        return results
    query = Scalar.query.filter_by(job_id=stage.job_id)
    if not full:
        latest = db.session.query(Scalar.name,func.max(Scalar.step).label("step")).filter_by(
            job_id=stage.job_id).group_by(Scalar.name).subquery()
        query = query.join(latest,and_(Scalar.name==latest.c.name,Scalar.step==latest.c.step))
    uploaded = {}
    for point in query.order_by(Scalar.step):
        uploaded.setdefault(point.name,{})[point.step] = point.value
    return merge_samples(results,uploaded,full)


def merge_samples(results, uploaded, full):
    series = dict(results.get("series",{}))
    metrics = dict(results.get("metrics",{}))
    for name,points in uploaded.items():
        previous = series.get(name,[])
        if not full and previous:
            previous = [previous[-1]]
        combined = sorted((dict(previous) | points).items())
        series[name] = combined
        metrics[name] = combined[-1][1]
    results.update(metrics=metrics,series=series)
    return results


def row(s, job, rule, series_detail=True, compact=None, samples=None):
    wait = current_app.extensions["scheduler"].explain_job(job) if series_detail and job and job.status=="queued" else {}
    if compact is None:
        results = stage_results(s,series_detail)
    else:
        results = dict(compact)
        if s.job_id:
            merge_samples(results, samples.get(s.job_id,{}), False)
    progress=measurement(s,job,rule or {},results)
    if not series_detail:
        results.pop("series",None)
    state = "paused" if job and job.is_paused() else s.state
    public_state = execution_state(state, s.message)
    return {"execution_state":public_state,"applicable":public_state!="not_applicable","progress":progress,"id":s.id,"variant":s.variant,"name":s.name,"params":s.params,"state":state.removeprefix("snapshot_"),
            "job_id":s.job_id,"attempts":s.attempts,"artifacts":s.artifacts,"results":results,
            "server":job.assigned_server if job else "", "message":s.message or wait.get("message","")}


def encoded(run, series_detail=True, pairs=None, samples=None):
    specs = run.plan.get("stages", {})
    if pairs is None:
        query = db.session.query(Stage, Job).outerjoin(Job, Stage.job_id == Job.id).filter(Stage.run_id == run.id)
        pairs = ((s,job,None) for s,job in query.order_by(Stage.id))
    column = axis_names(run.plan)[1]
    per_column = run.plan.get("progress_by_column", {})
    stages = [row(s,job,per_column.get((s.params or {}).get(column), specs.get(s.name, {}).get("progress")),series_detail,compact,samples) for s,job,compact in pairs]
    for stage in stages:
        stage["identity"] = stage_identity(run.plan, stage["params"])
        stage["input_refs"] = specs.get(stage["name"], {}).get("inputs", {})
    snapshot = run.plan.get("snapshot") or {}
    receipts = {tuple(r["at"]):r for r in snapshot.get("receipts", [])}
    for stage in stages:
        coord = tuple(stage["params"].get(k) for k in run.plan.get("matrix", {}))
        if coord in receipts:
            stage["receipt"] = receipts[coord]
    return {"evaluation_audit":evaluation_audit(run.plan,stages),"snapshot":run.plan.get("snapshot"),"grid":build_grid(run.plan, stages),"id":run.id,"project":run.plan["project"],"experiment":run.plan["experiment"],
            "protocol":run.plan.get("protocol","default"),"scope":run.plan["scope"],
            "stages":stages}


@bp.errorhandler(ValueError)
def bad(exc):
    return jsonify(error=str(exc),code="invalid_request"),422


@bp.get("/agent-guide")
def agent_guide():
    name = "AUTOPILOT.md" if request.args.get("topic")=="autopilot" else "SKILL.md"
    guide = Path(__file__).resolve().parents[1] / "skills/gpuq-experiments" / name
    return Response(guide.read_text(encoding="utf-8"), mimetype="text/markdown")


@bp.get("/schedule/frames")
def schedule_frames():
    planner = current_app.extensions["scheduler"].planner
    data = planner.frames.read(history=request.args.get("history")=="1")
    data.update(mode=planner.mode, error=bool(planner.report.get("error")))
    res = jsonify(data)
    res.cache_control.no_cache = True
    res.add_etag()
    return res.make_conditional(request)


@bp.get("/schedule")
def schedule_report():
    planner = current_app.extensions["scheduler"].planner
    return jsonify(planner.report or {"mode":planner.mode,"engine":"initializing","jobs":[],"hosts":[]})


OPERATIONS = {
    "changes": "GET /api/v2/ops/changes",
    "compatibility": "POST /api/v2/ops/compatibility",
    "summary": "GET /api/v2/ops/summary",
    "frames": "GET /api/v2/ops/frames",
    "recovery": "GET /api/v2/ops/recovery",
    "inspect": "GET /api/v2/ops/jobs/{id}/inspect",
    "job_lookup": "GET /api/jobs/by-key?key={key}",
}


@bp.get("/capabilities")
def capabilities():
    return jsonify(version=2,mode=MODE,operations=OPERATIONS,autopilot={"guide":"/api/v2/agent-guide?topic=autopilot","paused":"/api/v2/runs/paused","resume":"POST /api/v2/runs/{id}/resume","triggers":["checkpoint","condition","retry"]},quickstart="/api/v2/quickstart",queue="/api/v2/queue",schedule="GET /api/v2/schedule",evaluation_audit="/api/v2/runs/{id}/audit",scopes=[s.name for s in Server.query.all()],
                   agent_guide="/api/v2/agent-guide",openapi="/api/v2/openapi.json",example="/api/v2/example",preview="POST /api/v2/plans/preview",submit="POST /api/v2/runs",
                   lookup="/api/v2/submissions/by-key?key={key}",placement="GET /api/v2/jobs/{id}/explain",
                   fleet={"free":"GET /api/gpus/available","inventory":"GET /api/resources","mode":"GET or PUT /api/scheduler/mode","jobs":"GET or POST /api/jobs","preflight":"GET /api/resources/preflight","conda":"GET or POST /api/conda/migrations"},manual_eval="POST /api/v2/runs/{id}/evaluate",headers={"Idempotency-Key":"required for submission"},status="GET /api/v2/runs/{id}",compact_progress="GET /api/v2/runs/{id}/progress (If-None-Match)",ledger="GET /api/v2/ledger?project=...&protocol=...",
                   progress_matrix={"response":"runs[].grid","axes":"progress_view.row / column","measurement":"stages.<name>.progress: {tag, read: value|step, unit, total or total_tag}"},
                   identity={"setting":"Project setting name or matrix template","config":"Project config path template","association":"Declare needs and inputs referring to the training checkpoint output; record its real step during evaluation."},
                   visualization={"authoring_default":"Use a standard TensorBoard writer in training and evaluation, write real metrics to TENSORBOARD_LOG_DIR, flush and close.", "format":"TensorBoard event files","logdir_env":"TENSORBOARD_LOG_DIR","ui":"embedded native TensorBoard","groups":"GET /api/v2/groups"},
                   scalar_upload="POST /api/v2/stages/{id}/metrics",tensorboard="POST /api/v2/tensorboard",results_import="POST /api/v2/import",retry="POST /api/v2/stages/{id}/retry")


@bp.get("/quickstart")
def quickstart():
    return jsonify(mode=MODE, operations=OPERATIONS, example="/api/v2/example", preview="/api/v2/plans/preview", commands=[
        "gpuq-web example > experiment.json",
        "gpuq-web plan experiment.json",
        "gpuq-web run experiment.json --key PROJECT/EXPERIMENT/VERSION",
        "gpuq-web progress RUN_ID", "gpuq-web audit RUN_ID", "gpuq-web evaluate RUN_ID --stage STAGE_ID"],
        usage="单条命令用 submit；有训练、评测或矩阵的实验用 plan 和 run。",
        instructions="沙箱可直接运行示例。要练习手动补评测，将 stages.evaluate.when 设为 manual。" if MODE=="sandbox" else
        "正式环境需替换示例的 workspace、允许主机、训练和评测命令、checkpoint 相对路径，再预演。")


@bp.get("/example")
def example():
    names=[s.name for s in Server.query.filter_by(schedule_enabled=True)]
    return jsonify(project="vision",experiment="learning-rate",workspace="/workspace",shared_workspace=True,
                   protocol="toy-v1",identity={"setting":"learning-rate"},scope={"allowed_servers":names},matrix={"seed":[1,2]},stages={
                   "train":{"command":"gpuq-demo-train {seed} {output_dir}","resources":{"gpu_count":1},
                            "progress":{"tag":"train/loss","read":"step","unit":"step"},
                            "outputs":{"checkpoint":"train.json"}},
                   "evaluate":{"command":"gpuq-demo-evaluate {inputs.model} {output_dir}","needs":["train"],
                               "inputs":{"model":"train.checkpoint"},"resources":{"gpu_count":0},
                               "outputs":{}}})


def adoptions(plan,variants):
    require(isinstance(plan.get("adopt",[]),list),"adopt must be a list")
    adopted={}
    for record in plan.get("adopt",[]):
        require(isinstance(record,dict),"invalid adoption record")
        key=(record.get("variant"),record.get("stage"))
        require(type(key[0]) is int and 0<=key[0]<len(variants) and key[1] in plan["stages"] and key not in adopted,"invalid adopted stage")
        spec=plan["stages"][key[1]]
        require(record.get("server") in spec.get("allowed_servers",plan["scope"]["allowed_servers"]),"artifact host outside scope")
        require(isinstance(record.get("output_dir"),str), "adopted output_dir must be a path")
        directory=PurePosixPath(record["output_dir"])
        require(directory.is_absolute() and ".." not in directory.parts and directory.is_relative_to(plan["workspace"]),"output_dir must be inside workspace")

        adopted[key]=record
    return adopted


def payload():
    data=request.get_json()
    try:
        variants=validate(data)
        adopted=adoptions(data,variants)
    except (TypeError,KeyError,AttributeError) as exc:
        raise ValueError("invalid manifest field") from exc
    return data,variants,adopted


@bp.post("/plans/preview")
def preview():
    data,variants,_=payload()
    inventory=current_app.extensions["resource_inventory"]
    stages={}
    for name,spec in data["stages"].items():
        res=spec.get("resources",{})
        count=res.get("gpu_count",1)
        names=spec.get("allowed_servers",data["scope"]["allowed_servers"])
        types="|".join(res.get("gpu_types",[]))
        options=inventory.recommend(count,types,res.get("min_free_memory_mib",0),allowed_servers=set(names)) if count else [
            {"server":s["server"]} for s in inventory.snapshot() if s["server"] in names and not s.get("stale") and s["status"]=="online" and s.get("schedule_enabled")]
        stages[name]={"inputs":spec.get("inputs",{}),"needs":spec.get("needs",[]),"allowed":names,"resource_ready":[r["server"] for r in options]}
    return jsonify(autopilot=data.get("autopilot"),matrix=data.get("matrix",{}),total_stages=len(variants)*len(stages),cells=variants[:8],combinations=len(variants), stages=stages, example_identity=stage_identity(data, variants[0]))


@bp.errorhandler(OperationalError)
def unavailable_database(exc):
    db.session.rollback()
    if "locked" in str(exc.orig).lower() or "busy" in str(exc.orig).lower():
        return jsonify(error="数据库正在写入，请使用同一幂等键重试",retryable=True),503,{"Retry-After":"2"}
    raise exc


def prior_submission(run,plan,digest):
    if run.digest!=digest or list(run.plan.get("matrix",{}))!=list(plan.get("matrix",{})):
        return jsonify(error="idempotency key already used for another manifest"),409
    return jsonify(encoded(run))


def prepare_adoption(stage,spec,record,dest):
    from types import SimpleNamespace
    stage.attempts=[{"output_dir":record["output_dir"],"source":"import"}]
    server = Server.query.filter_by(name=record["server"]).one()
    stage.results = AttemptReader(dest).scan(ssh_manager, server, resolve_server_path(server, record["output_dir"]+"/tensorboard"))
    require(spec.get("outputs") or any(dest.rglob("events.out.tfevents.*")), "no declared artifacts or TensorBoard events to adopt")
    collect(stage,spec,SimpleNamespace(assigned_server=server.name),folder=dest)


@bp.post("/runs")
def submit():
    from contextlib import nullcontext
    plan,variants,adopted=payload()
    token=request.headers.get("Idempotency-Key","")
    require(0<len(token)<=160,"Idempotency-Key required")
    digest=hashlib.sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest()
    existing=Run.query.filter_by(token=token).first()
    if existing:
        return prior_submission(existing,plan,digest)
    run=Run(token=token,digest=digest,plan=plan)
    root=Path(current_app.config["TENSORBOARD_ROOT"])
    if adopted:
        root.mkdir(parents=True,exist_ok=True)
    # Stage remote files on the same filesystem before taking SQLite's
    # writer lock. A duplicate request never needs the remote host again.
    with tempfile.TemporaryDirectory(dir=root,prefix=".adopt-") if adopted else nullcontext() as tmp:
        prepared={}
        for (i,name),record in adopted.items():
            stage=Stage(variant=i,name=name,params=variants[i])
            dest=Path(tmp)/str(i)/name
            try:
                prepare_adoption(stage,plan["stages"][name],record,dest)
            except (OSError, SSHException, EOFError, RuntimeError) as exc:
                return jsonify(error=f"暂时无法采集已有结果 {name} ({type(exc).__name__})",retryable=True),503,{"Retry-After":"5"}
            except (KeyError,IndexError,TypeError) as exc:
                raise ValueError(f"invalid adopted output for {name}") from exc
            prepared[i,name]=(stage,dest)
        db.session.add(run)
        try:
            db.session.flush()
            for i,params in enumerate(variants):
                for name,spec in plan["stages"].items():
                    if (i,name) in prepared:
                        stage=prepared[i,name][0]
                        stage.run_id=run.id
                    else:
                        state="manual" if spec.get("when")=="manual" else "pending"
                        stage=Stage(run_id=run.id,variant=i,name=name,params=params,state=state)
                    db.session.add(stage)
            for stage,tmpdest in prepared.values():
                if tmpdest.exists():
                    dest=stage_dir(run,stage)/"attempt-1"
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    os.replace(tmpdest,dest)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            existing=Run.query.filter_by(token=token).first()
            if not existing:
                raise
            return prior_submission(existing,plan,digest)
    current_app.extensions["scheduler"].wake()
    return jsonify(encoded(run)),201


@bp.get("/runs/paused")
def paused_runs():
    C=autopilot.RunControl
    rows=db.session.query(Run,C.reason).join(C,C.run_id==Run.id).filter(C.reason!="").order_by(Run.id.desc())
    return jsonify(runs=[dict(id=r.id,project=r.plan["project"],experiment=r.plan["experiment"],reason=reason)
                         for r,reason in rows])


@bp.post("/runs/<int:key>/resume")
def resume_run(key):
    db.get_or_404(Run,key)
    C=autopilot.RunControl
    changed=C.query.filter(C.run_id==key,C.reason!="").update({"reason":"","failures":{}})
    db.session.commit()
    if changed:
        current_app.extensions["scheduler"].wake()
    return jsonify(resumed=bool(changed))


@bp.get("/runs")
def runs():
    q=Run.query
    for k in ("project","protocol"):
        if k in request.args:
            from sqlalchemy import func
            expr=Run.plan[k].as_string()
            if k=="protocol":expr=func.coalesce(expr,"default")
            q=q.filter(expr==request.args[k])
    if request.args.get("view")=="ledger" and request.args.get("native")=="1":
        require("project" in request.args and "protocol" in request.args, "project and protocol required")
        ids = [entry["id"] for entry in ledger_index(request.args["project"],request.args["protocol"], current=True)
               if not entry["source"] and (not request.args.get("family") or entry["family"]==request.args["family"])]
        return jsonify(ledger_records(Run.query.filter(Run.id.in_(ids)).order_by(Run.id.desc()).all()))
    data=[encoded(r,request.args.get("view")!="ledger") for r in q.order_by(Run.id.desc())]
    if request.args.get("view")=="chart":
        for r in data:
            for s in r["stages"]:
                series=s["results"].get("series",{})
                for key,points in series.items():
                    if len(points)>512:
                        stride=math.ceil(len(points)/250)
                        selected=[points[0],points[-1]]
                        for i in range(0,len(points),stride):
                            chunk=points[i:i+stride]
                            selected.extend((min(chunk,key=lambda p:p[1]),max(chunk,key=lambda p:p[1])))
                        series[key]=sorted(dict(selected).items())
    return jsonify(data)


class RunCatalog:
    """Index immutable submissions once. Never cache job status, progress or scores."""
    def __init__(self):
        self.lock = Lock()
        self.scopes = {}
        self.last_id = 0
        self.size = 0

    def read(self):
        # GPUQ only appends run plans. Changes to existing jobs are in stage/jobs.
        # Publish a new mapping so another reader never sees a partial update.
        from sqlalchemy import func
        with self.lock:
            newest = db.session.query(func.max(Run.id)).scalar() or 0
            size = db.session.query(func.count()).select_from(Run).scalar()
            if newest == self.last_id and size == self.size:
                return self.scopes
            start = self.last_id if newest > self.last_id and size > self.size else 0
            fields = func.json_extract(Run.plan, "$.project", "$.protocol", "$.experiment",
                                       "$.snapshot.source", "$.snapshot.as_of", "$.matrix", "$.progress_view")
            changes = {}
            for key, raw in db.session.query(Run.id, fields).filter(
                    Run.id > start, Run.id <= newest).order_by(Run.id.desc()):
                project, protocol, name, source, stamp, dims, view = json.loads(raw)
                scope = (project, protocol or "default")
                dims = dims or {}
                shape = None if source else (axis_names({"matrix":dims,"progress_view":view or {}}),sorted(dims))
                family = hashlib.sha256(json.dumps([*scope,name,source,shape],ensure_ascii=False).encode()).hexdigest()[:32]
                entry = dict(id=key,experiment=name,source=source,as_of=stamp,family=family)
                if source:
                    entry["planned"] = math.prod(map(len,dims.values()))
                else:
                    entry["axes"] = list(dims)
                changes.setdefault(scope,[]).append(entry)
            scopes = self.scopes.copy() if start else {}
            for scope, entries in changes.items():
                if scope in scopes:
                    entries.extend(dict(old) for old in scopes[scope][0])
                mark_current(entries)
                live = [e for e in entries if e["current"]]
                scopes[scope] = entries, live, Counter(e["family"] for e in entries)
            self.scopes = dict(sorted(scopes.items(),key=lambda pair:-pair[1][0][0]["id"]))
            self.last_id, self.size = newest, size
            return self.scopes


def run_catalog():
    return current_app.extensions.setdefault("gpuq_catalog", RunCatalog()).read()


def ledger_index(project, protocol, *, activity=False, current=False, family=None):
    history, live, versions = run_catalog().get((project,protocol), ([],[],{}))
    selected = live if current else history
    if family:
        selected = [e for e in selected if e["family"] == family]
    sizes = Counter() if current and activity else None
    counts = activity_counts(selected, "family", sizes) if activity else {}
    result = []
    for item in selected:
        entry = dict(item)
        entry.pop("planned",None)
        if not activity:
            entry.pop("axes",None)
        elif item["current"]:
            entry["activity"] = counts[item["family"]]
        if current:
            entry["versions"] = versions[item["family"]]
            if sizes is not None:
                entry["stage_count"] = sizes[item["id"]]
        result.append(entry)
    return result


@bp.get("/ledger")
def ledger():
    require(request.args.get("project"),"project is required")
    return jsonify(ledger_index(request.args["project"], request.args.get("protocol","default"),
                                activity=request.args.get("activity") == "1",
                                current=request.args.get("current") == "1",
                                family=request.args.get("family") or None))


@bp.get("/runs/<int:key>/progress")
def compact_progress(key):
    from collections import Counter
    from sqlalchemy import func
    # For immutable publications the digest also tracks the complete source and scores.
    record = db.session.query(Run.digest, Run.plan["experiment"].as_string(),
        Run.plan["snapshot"]["source"].as_string(), Run.plan["matrix"], Run.plan["stages"]).filter(Run.id == key).first_or_404()
    if record[2] and request.args.get("follow")=="1":
        plan = db.session.get(Run,key).plan
        index = ledger_index(plan["project"],plan.get("protocol","default"))
        match = next(entry for entry in index if entry["id"]==key)
        latest = next(entry["id"] for entry in index if entry["family"]==match["family"] and entry["current"])
        if latest != key:
            return compact_progress(latest)
    counts = Counter()
    active = []
    fingerprint = hashlib.sha256(('ledger-2:'+record.digest).encode())
    if record[2]:
        for state, message in db.session.query(Stage.state, Stage.message).filter_by(run_id=key):
            counts[execution_state(state,message)] += 1
    else:
        spec = db.session.get(Run,key).plan.get("stages",{})
        for stage, job in db.session.query(Stage,Job).outerjoin(Job,Stage.job_id==Job.id).filter(Stage.run_id==key).order_by(Stage.id):
            counts[stage.state] += 1
            results = stage_results(stage,False)
            progress = measurement(stage,job,spec.get(stage.name,{}).get("progress",{}),results)
            item = [stage.id,stage.state,stage.job_id,progress,results,stage.message,stage.attempts,stage.artifacts,
                    job.assigned_server if job else None]
            fingerprint.update(json.dumps(item, sort_keys=True).encode())
            if stage.state=="running" and len(active)<4:
                active.append({"stage":stage.name,"job":stage.job_id,**progress})
    revision = fingerprint.hexdigest()[:20]
    planned = math.prod(len(v) for v in (record[3] or {}).values())*len(record[4] or {"import":{}})
    response = jsonify(id=key, unreported=max(0,planned-sum(counts.values())), completed=counts.get("completed",0), applicable=max(planned,sum(counts.values()))-counts.get("not_applicable",0), excluded=counts.get("not_applicable",0), experiment=record[1], states=dict(counts), active=active, revision=revision)
    response.set_etag(revision)
    return response.make_conditional(request)


@bp.get("/runs/<int:key>/audit")
def audit(key):
    return jsonify(encoded(db.get_or_404(Run,key), False)["evaluation_audit"])


def comparison_groups(activity=True):
    groups = []
    entries = []
    for scope, (history, live, _) in run_catalog().items():
        groups.append(dict(project=scope[0],protocol=scope[1],count=len(history),
                           tensorboard="/tensorboard/"+group_key(*scope)+"/"))
        if activity:
            entries.extend(dict(item,scope=scope) for item in live)
    if activity:
        counts = activity_counts(entries, "scope")
        for group in groups:
            group["activity"] = counts[group["project"],group["protocol"]]
    return groups


def activity_counts(entries, group_field, sizes=None):
    """Use the same stage and coverage rules for both comparison and experiment menus."""
    from collections import Counter, defaultdict
    from sqlalchemy import func

    totals = defaultdict(Counter)
    current = {e["id"]: e for e in entries if e["current"]}
    # External publications are immutable. Only newly published versions need
    # their potentially large matrix scanned. Live job activity is never cached.
    cache = current_app.extensions.setdefault("snapshot_counts", {})
    pending = []
    for key,entry in current.items():
        if entry["source"] and key in cache:
            count,summary = cache[key]
            totals[entry[group_field]].update(summary)
            if sizes is not None:
                sizes[key] = count
        else:
            pending.append(key)
    for start in range(0,len(pending),500):
        batch=pending[start:start+500]
        grouped=defaultdict(Counter)
        seen=Counter()
        # Old publications can encode N/A in the message. Read just that
        # column when required, using exactly the matrix's normalization.
        from sqlalchemy import case
        note=case((Stage.state=="snapshot_observed",Stage.message),else_="")
        rows = db.session.query(Stage.run_id,Stage.state,Job.status,Job.paused,note,
            func.count(Stage.id)).outerjoin(Job,Stage.job_id==Job.id).filter(
                Stage.run_id.in_(batch)).group_by(Stage.run_id,Stage.state,Job.status,Job.paused,note)
        for key,state,status,paused,message,count in rows:
            seen[key]+=count
            if execution_state(state,message)=="not_applicable":
                continue
            if state in ("running","queued","paused") and status:
                if status=="queued" and paused:
                    state="paused"
                else:
                    state=status if status in ("running","queued") else "verifying"
            if state not in ("running","queued","snapshot_running","snapshot_queued","completed"):
                state="unfinished"
            grouped[key][state]+=count
        for key in batch:
            entry=current[key]
            if sizes is not None:
                sizes[key]=seen[key]
            if entry["source"]:
                missing=entry["planned"]-seen[key]
                if missing>0:
                    grouped[key]["unfinished"]+=missing
                if len(cache)>=4096:
                    cache.clear()
                cache[key]=seen[key],dict(grouped[key])
            totals[entry[group_field]].update(grouped[key])
    return totals


@bp.get("/groups")
def groups():
    return jsonify(comparison_groups(request.args.get("activity") == "1"))


@bp.get("/runs/<int:key>")
def run_detail(key):
    record = db.get_or_404(Run,key)
    if request.args.get("view") == "ledger":
        return jsonify(ledger_records([record])[0])
    return jsonify(encoded(record))


@bp.post("/stages/<int:key>/retry")
def retry(key):
    stage=db.get_or_404(Stage,key)
    if stage.job_id:
        previous=db.session.get(Job,stage.job_id)
        if previous and previous.status=="canceled" and previous.cleanup_warning:
            return jsonify(error="Previous attempt still has unconfirmed processes"),409
    if stage.state in FINAL | {"invalid","blocked"}:
        Stage.query.filter_by(id=key,state=stage.state).update({"job_id":None,"state":"pending","message":"","results":{},"artifacts":{}})
        db.session.commit()
        current_app.extensions["scheduler"].wake()
    spec = db.session.get(Run,stage.run_id).plan["stages"].get(stage.name,{})
    return jsonify(row(stage,db.session.get(Job,stage.job_id) if stage.job_id else None,spec.get("progress")))


@bp.post("/import")
def import_results():
    return store_import(request.get_json())


def import_matrix(data):
    """Record externally observed cells. Observations never enter the scheduler's active states."""
    source = data.get("snapshot")
    require(isinstance(source,dict) and all(isinstance(source.get(k),str) and source[k].strip()
            for k in ("source","as_of")), "snapshot requires source and as_of")
    matrix = data.get("matrix")
    require(isinstance(matrix,dict) and matrix and all(isinstance(values,list) and values and
            all(isinstance(v,str) and v for v in values) and len(set(values))==len(values)
            for values in matrix.values()), "expected unique string matrix coordinates")
    require(math.prod(map(len,matrix.values())) <= 1000, "matrix exceeds 1000 combinations")
    plan = {k:data[k] for k in ("project","experiment","protocol","matrix","snapshot")}
    plan.update(scope={},progress_view=data.get("progress_view",{}),stages={"report":{"progress":data.get("progress",{})}})
    validate_progress(plan)
    if "progress_by_column" in data:
        column = axis_names(plan)[1]
        rules = data["progress_by_column"]
        require(column and isinstance(rules,dict) and set(rules)<=set(matrix[column]), "unknown progress column")
        for rule in rules.values():
            validate_progress({"stages":{"report":{"progress":rule}}})
        plan["progress_by_column"] = rules
    variants = {at:i for i,at in enumerate(itertools.product(*matrix.values()))}
    cells = data.get("cells")
    require(isinstance(cells,list) and len(cells)<=len(variants), "expected a list of observed cells")
    seen = set()
    stages = []
    for cell in cells:
        require(isinstance(cell,dict) and isinstance(cell.get("at"),list) and
                all(isinstance(v,str) for v in cell["at"]), "invalid cell coordinates")
        at = tuple(cell["at"])
        state = cell.get("state")
        require(at in variants and at not in seen, "unknown or repeated cell")
        require(state in ("completed","observed","paused","queued","running","failed","pending","not_applicable","awaiting_run"), "invalid observation state")
        seen.add(at)
        message = cell.get("message","")
        require(isinstance(message,str), "cell message must be text")
        # Completed is already terminal. All other imported states are display-only.
        stored_state = "completed" if state=="completed" else "snapshot_"+state
        stages.append(Stage(variant=variants[at], name="report", params=dict(zip(matrix,at)), state=stored_state,
                            results=checked_result(cell), message=message))
    receipts = source.get("receipts", [])
    require(isinstance(receipts,list) and len(receipts)<=len(cells), "invalid snapshot receipts")
    receipt_coords = set()
    for receipt in receipts:
        require(isinstance(receipt,dict) and isinstance(receipt.get("at"),list) and all(isinstance(k,str) for k in receipt["at"]), "invalid receipt coordinate")
        at = tuple(receipt["at"])
        require(at in seen and at not in receipt_coords and type(receipt.get("job_id")) is int, "invalid or repeated receipt")
        job = db.session.get(Job,receipt["job_id"])
        require(job is not None and job.name==receipt.get("job_name"), "receipt must match the original job ID and name")
        receipt_coords.add(at)
    if "evaluation_policy" in source:
        policy = source["evaluation_policy"]
        lineage = source.get("lineage")
        require(isinstance(lineage,dict) and isinstance(policy,dict) and set(policy)<={"tasks","checkpoints"}, "evaluation_policy requires checkpoint lineage")
        tasks = policy.get("tasks",matrix.get(lineage.get("task_axis"),[]))
        require(isinstance(tasks,list) and tasks and all(isinstance(t,str) and t in matrix.get(lineage.get("task_axis"),[]) for t in tasks) and len(set(tasks))==len(tasks),"invalid expected evaluation tasks")
        rule = policy.get("checkpoints","latest_saved")
        require(rule in ("latest_saved","all_saved") or isinstance(rule,list) and rule and all(type(v) is int and v>=0 for v in rule) and len(set(rule))==len(rule),"invalid expected checkpoints")
    if "lineage" in source:
        from result_lineage import named_series
        named_series(source["lineage"], matrix, ((s.params, s.results) for s in stages))
    return plan,stages


def store_import(data, raw_events=None):
    require(isinstance(data,dict),"expected JSON object")
    for field in ("project","experiment","protocol"):
        require(isinstance(data.get(field),str) and data[field].strip(),f"{field} required")
    matrix_import = raw_events is None and "snapshot" in data
    if matrix_import:
        plan,stages = import_matrix(data)
    else:
        result=checked_result(data) if raw_events is None else {k:data[k] for k in ("metrics","series")}
        require(raw_events is not None or result["metrics"] or result["series"],"no metrics or series")
        plan={k:data[k] for k in ("project","experiment","protocol")} | {"scope":{},"stages":{}}
        stages=[Stage(variant=0,name="import",state="completed",params=data.get("params",{}),results=result)]
    if "identity" in data:
        plan["identity"] = data["identity"]
        for stage in stages:
            stage_identity(plan, stage.params)
    token=request.headers.get("Idempotency-Key","")
    require(0<len(token)<=160,"Idempotency-Key required")
    digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    run=Run.query.filter_by(token=token).first()
    if run is None:
        run=Run(plan=plan,token=token,digest=digest)
        db.session.add(run)
        try:
            db.session.flush()
            for stage in stages:
                stage.run_id=run.id
                db.session.add(stage)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            run=Run.query.filter_by(token=token).first()
            if run is None:
                raise
    if run.digest!=digest or list(run.plan.get("matrix",{}))!=list(plan.get("matrix",{})):
        return jsonify(error="conflicting import key"),409
    # Never hold SQLite's writer lock while creating events. A retry with
    # the same key can finish a publication interrupted after DB commit.
    try:
        for stage in Stage.query.filter_by(run_id=run.id):
            folder=stage_dir(run,stage)
            if raw_events is None:
                legacy_events(folder/"summary" if matrix_import else folder,stage.results)
            else:
                folder.mkdir(parents=True,exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=folder,delete=False) as pending:
                    pending.write(raw_events)
                os.replace(pending.name,folder / "events.out.tfevents.import")
    except OSError:
        return jsonify(error="已保存结果，TensorBoard 文件待重试",id=run.id,retryable=True),503,{"Retry-After":"5"}
    return jsonify(encoded(run))


class PlacementEvent(db.Model):
    id=db.Column(db.Integer,primary_key=True)
    job_id=db.Column(db.Integer,index=True,nullable=False)
    created_at=db.Column(db.DateTime,server_default=db.func.now())
    detail=db.Column(db.JSON,nullable=False)


def candidates_for(job, inventory, hosts=None):
    from scheduler import parse_name_set
    allowed=parse_name_set(job.allowed_servers) if job.placement_mode=="auto" else {job.requested_server or job.server_name}
    excluded=parse_name_set(job.excluded_servers)
    result=[]
    for host in inventory.snapshot() if hosts is None else hosts:
        name=host["server"]
        types=(job.gpu_type or "").lower().split("|")
        matching=[g for g in host.get("gpus",[]) if any(t in g["name"].lower() for t in types) and
                  g["mem_total"]>=int(job.min_gpu_memory_mb or 0)]
        available=[g["gpu_index"] for g in matching if g.get("schedulable") and
                   g["mem_total"]-g["mem_used"]>=int(job.min_gpu_memory_mb or 0)]
        pinned = set(job.requested_gpu_list()) if job.placement_mode=="pinned" else set()
        if job.placement_mode=="pinned" and (job.requested_gpus or job.gpus or "").strip().lower()=="all":
            pinned={g["gpu_index"] for g in host.get("gpus",[])}
        if (allowed and name not in allowed) or name in excluded: reason="范围外"
        elif host["status"]!="online" or host.get("stale"): reason="离线或采样过期"
        elif not host.get("schedule_enabled",True): reason="禁用调度"
        elif not job.cpu_only and pinned and not pinned.issubset(available): reason="指定卡不可用"
        elif not job.cpu_only and job.require_contiguous and not any(
            all(card+offset in available for offset in range(job.gpu_count or 1)) for card in available): reason="同机连续可用卡不足"
        elif not job.cpu_only and len(available)<(job.gpu_count or len(job.requested_gpu_list()) or 1): reason="同机可用卡不足"
        else: reason="资源初筛通过"
        result.append({"server":name,"available":available,"reason":reason})
    return result


@bp.get("/queue")
def queue_overview():
    inventory = current_app.extensions["resource_inventory"]
    hosts = inventory.snapshot()
    queued = Job.query.filter_by(status="queued")
    query = queued.filter(Job.paused.is_(False))
    jobs = query.order_by(Job.created_at,Job.id).limit(20)
    items = []
    for job in jobs:
        options = [h for h in candidates_for(job,inventory,hosts) if h["reason"]!="范围外"]
        items.append(dict(id=job.id,name=job.name,created_at=job.created_at.isoformat()+"Z", cpu_only=job.cpu_only,
                          gpu_count=job.gpu_count, hosts=options, current=current_app.extensions["scheduler"].explain_job(job)))
    return jsonify(total=query.count(),paused=queued.filter(Job.paused.is_(True)).count(),oldest=items)


@bp.get("/jobs/<int:key>/explain")
def explain(key):
    job=db.get_or_404(Job,key)
    events=PlacementEvent.query.filter_by(job_id=key).order_by(PlacementEvent.id.desc()).limit(20)
    return jsonify(candidates=candidates_for(job,current_app.extensions["resource_inventory"]),
                   current=current_app.extensions["scheduler"].explain_job(job) if job.status=="queued" else {"status":job.status},
                   history=[{"at":e.created_at.isoformat(),"detail":e.detail} for e in events])


@bp.get("/submissions/by-key", defaults={"key":None})
@bp.get("/submissions/by-key/<key>")
def find_submission(key):
    key=key or request.args.get("key")
    require(isinstance(key,str) and key, "key is required")
    return jsonify(encoded(Run.query.filter_by(token=key).first_or_404()))


@bp.post("/runs/<int:key>/evaluate")
def queue_evaluations(key):
    run=db.get_or_404(Run,key)
    released=[]
    query = Stage.query.filter_by(run_id=key,state="manual")
    payload = request.get_json(silent=True)
    if request.data and not isinstance(payload,dict):
        raise ValueError("expected an object")
    if payload:
        require(set(payload)=={"stage_id"} and type(payload["stage_id"]) is int,"expected stage_id")
        query = query.filter_by(id=payload["stage_id"])
    for s in query:
        ready=Stage.query.filter_by(run_id=key,variant=s.variant,state="completed").all()
        if set(run.plan["stages"][s.name].get("needs",[]))<={p.name for p in ready}:
            if Stage.query.filter_by(id=s.id,state="manual").update({"state":"pending"}):
                released.append(s.id)
    db.session.commit()
    current_app.extensions["scheduler"].wake()
    return jsonify(released=released)


@bp.post("/stages/<int:key>/metrics")
def log_metrics(key):
    """Idempotent scalar samples from running jobs; bind samples to this attempt."""
    s=db.get_or_404(Stage,key)
    body=request.get_json()
    require(isinstance(body,dict) and s.job_id and body.get("job_id")==s.job_id, "wrong stage attempt")
    result=checked_result(body)
    require(bool(result["series"]),"series required")
    for metric, points in result["series"].items():
        from sqlalchemy.dialects.sqlite import insert
        rows=[dict(job_id=s.job_id,name=metric,step=x,value=y) for x,y in points]
        if rows:
            stmt=insert(Scalar)
            db.session.execute(stmt.on_conflict_do_update(index_elements=["job_id","name","step"],
                                set_={"value":stmt.excluded.value}),rows)
    db.session.commit()
    return jsonify(ok=True)


class Scalar(db.Model):
    job_id=db.Column(db.Integer,primary_key=True)
    name=db.Column(db.String(256),primary_key=True)
    step=db.Column(db.Float,primary_key=True)
    value=db.Column(db.Float,nullable=False)


@bp.get("/openapi.json")
def openapi():
    manifest={"type":"object","required":["project","experiment","workspace","scope","stages"],
              "properties":{"project":{"type":"string"},"experiment":{"type":"string"},"workspace":{"type":"string"},
              "scope":{"type":"object","required":["allowed_servers"],"properties":{"allowed_servers":{"type":"array","minItems":1,"items":{"type":"string"}}}},
              "matrix":{"type":"object","additionalProperties":{"type":"array","items":{}}},"stages":{"type":"object","minProperties":1,
              "additionalProperties":{"type":"object","required":["command"],"properties":{"command":{"type":"string"},
              "needs":{"type":"array","items":{"type":"string"}},"resources":{"type":"object"},"outputs":{"type":"object"}}}}}}
    props=manifest["properties"]
    props["autopilot"]={"type":"object","additionalProperties":False,"properties":{
        key:{"type":"integer","minimum":1,"maximum":1000} for key in ("max_in_flight","pause_after_failures")}}
    props["identity"]={"type":"object","additionalProperties":False,"properties":{
        "setting":{"type":"string","description":"Exact project setting name; matrix placeholders allowed."},
        "config":{"type":"string","description":"Project config path, optionally templated with matrix values."}}}
    props["stages"]["additionalProperties"]["properties"]["inputs"]={"type":"object","additionalProperties":{"type":"string"},"description":"Map input names to upstreamStage.output; evaluation references the checkpoint actually consumed."}
    props["progress_view"]={"type":"object","properties":{"row":{"type":"string"},"column":{"type":"string"}},"additionalProperties":False}
    props["stages"]["additionalProperties"]["properties"]["progress"]={
        "type":"object","properties":{"tag":{"type":"string"},"read":{"enum":["value","step"]},
        "unit":{"type":"string"},"total":{"type":"number","exclusiveMinimum":0},"total_tag":{"type":"string"}},"additionalProperties":False}
    import_schema={"type":"object","properties":{"identity":props["identity"],"matrix":props["matrix"],
        "snapshot":{"type":"object","properties":{"source":{"type":"string"},"as_of":{"type":"string"},
            "lineage":{"type":"object","required":["axis","task_axis","settings"],"properties":{
                "axis":{"type":"string"},"task_axis":{"type":"string"},"settings":{"type":"object","additionalProperties":{
                    "type":"object","required":["label"],"properties":{"label":{"type":"string"},"configs":{"type":"object"},
                    "saved":{"type":"object"},"observations":{"type":"object"},"continuations":{"type":"array","items":{"type":"object"}}}}}}}}},
        "cells":{"type":"array","items":{"type":"object"}}}}
    import_schema["properties"]["progress_by_column"]={"type":"object","additionalProperties":props["stages"]["additionalProperties"]["properties"]["progress"]}
    string={"type":"string"}
    integer={"type":"integer"}
    import_schema["properties"]["snapshot"]["properties"].update(owner=string,
        receipts={"type":"array","items":{"type":"object","required":["at","job_id","job_name"],
            "properties":{"at":{"type":"array","items":string},"job_id":integer,"job_name":string}}},
        evaluation_policy={"type":"object","properties":{"tasks":{"type":"array","items":string},
            "checkpoints":{"oneOf":[{"enum":["latest_saved","all_saved"]},{"type":"array","items":integer}]}}})
    props.update(verify_imports=string,protocol=string,shared_workspace={"type":"boolean"},priority=integer,environment=string,
        conda_source_server=string,conda_policy={"enum":["existing","auto_migrate","none"]},
        adopt={"type":"array","items":{"type":"object","required":["variant","stage","server","output_dir"],
            "properties":{"variant":{"type":"integer","minimum":0},"stage":string,"server":string,"output_dir":string}}})
    stage_props=props["stages"]["additionalProperties"]["properties"]
    stage_props.update(condition={"type":"object","required":["stage","metric","op","value"],"properties":{
        "stage":string,"metric":string,"op":{"enum":list(autopilot.OPS)},"value":{"type":"number"}}},
        retry={"type":"object","required":["max_retries","exit_codes"],"properties":{
        "max_retries":{"type":"integer","minimum":1,"maximum":3},"exit_codes":{"type":"array","items":integer},
        "resume_from":string}},
        when={"enum":["auto","manual","checkpoint"]},allowed_servers={"type":"array","items":string},
        resources={"type":"object","additionalProperties":False,"properties":{"gpu_count":{"type":"integer","minimum":0},
            "gpu_types":{"type":"array","items":string},"min_free_memory_mib":{"type":"integer","minimum":0},"service":string,
            "runtime_bound_s":{"type":"integer","minimum":0,"maximum":9999999}}},
        outputs={"type":"object","additionalProperties":string},result=string,
        metrics={"type":"object","additionalProperties":{"type":"object","required":["from","json_pointer"],
            "properties":{"from":string,"json_pointer":string}}})
    series={"type":"object","additionalProperties":{"type":"array","items":{"type":"array","minItems":2,
        "maxItems":2,"items":{"type":"number"}}}}
    result_props={"metrics":{"type":"object","additionalProperties":{"type":"number"}},"series":series}
    import_schema["required"]=["project","experiment","protocol"]
    import_schema["properties"].update(project=string,protocol=string,experiment=string,**result_props,
        progress=stage_props["progress"], progress_view=props["progress_view"],
        cells={"type":"array","items":{"type":"object","required":["at","state"],"properties":{
            "at":{"type":"array","items":string},"state":{"enum":["completed","observed","paused","queued","running","failed","pending","not_applicable","awaiting_run"]},
            "message":string,**result_props}}})
    paths={}
    for rule in current_app.url_map.iter_rules():
        if not rule.rule.startswith("/api/v2/"):continue
        path=re.sub(r"<(?:int:)?(\w+)>",r"{\1}",rule.rule)
        for verb in rule.methods-{"HEAD","OPTIONS"}:
            op={"operationId":rule.endpoint.split(".")[-1],"responses":{"200":{"description":"GPUQ response"}}}
            params=[{"name":arg,"in":"path","required":True,"schema":{"type":"integer" if "<int:"+arg+">" in rule.rule else "string"}} for arg in re.findall(r"{(\w+)}",path)]
            if rule.endpoint in ("workflow.submit","workflow.import_results","workflow.tensorboard_import"):
                params.append({"name":"Idempotency-Key","in":"header","required":True,"schema":{"type":"string"}})
            name=rule.endpoint.split(".")[-1]
            if name=="find_submission" and "{key}" not in path:
                op["operationId"]="lookup_by_query"
                params.append({"name":"key","in":"query","required":True,"schema":string})
            queries={"ledger":["project","protocol","current","activity","family"],
                     "runs":["project","protocol","view","native","family"],"run_detail":["view"],
                     "groups":["activity"],"agent_guide":["topic"],"schedule_frames":["history"],
                     "compact_progress":["follow"],"changes":["since","project","events"],
                     "frames":["before","limit"],"usage":["days"]}
            typed={"days":{"type":"integer","enum":[1,7,30]},"limit":{"type":"integer","minimum":1,"maximum":80},
                   "since":{"type":"integer","minimum":0}}
            for arg in queries.get(name,[]):
                params.append({"name":arg,"in":"query","required":arg=="project" and name=="ledger",
                               "schema":typed.get(arg,string)})
            if name=="compatibility":
                names={"type":"array","items":string}
                probe={"type":"object","anyOf":[{"required":["job_id"]},{"required":["cwd"]}],
                    "properties":{"job_id":integer,"cwd":string,"probe":{"type":"boolean","default":False},
                        "gpu_count":integer,"gpu_type":string,"min_gpu_memory_mb":integer,
                        "require_contiguous":{"type":"boolean"},"allowed_servers":names,"excluded_servers":names,
                        "conda_env":string,"conda_source_server":string,"output":string,"paths":names}}
                op["requestBody"]={"required":True,"content":{"application/json":{"schema":probe}}}
            if name=="compact_progress":
                params.append({"name":"If-None-Match","in":"header","schema":string})
                op["responses"]["304"]={"description":"Unchanged revision"}
            if name=="queue_evaluations":
                op["requestBody"]={"content":{"application/json":{"schema":{"type":"object","properties":{"stage_id":integer}}}}}
            if name=="submit":
                op["responses"]["201"]={"description":"Created run"}
            if name=="tensorboard_import":
                op["requestBody"]={"required":True,"content":{"multipart/form-data":{"schema":{"type":"object",
                    "required":["project","experiment","protocol","file"],"properties":{"project":string,"experiment":string,
                    "protocol":string,"file":{"type":"string","format":"binary"}}}}}}
            if name=="log_metrics":
                op["requestBody"]={"required":True,"content":{"application/json":{"schema":{"type":"object",
                    "required":["job_id","series"],"properties":{"job_id":integer,"series":series}}}}}
            if params:op["parameters"]=params
            if rule.endpoint in ("workflow.submit","workflow.preview"):
                op["requestBody"]={"required":True,"content":{"application/json":{"schema":manifest}}}
            if rule.endpoint=="workflow.import_results":
                op["requestBody"]={"required":True,"content":{"application/json":{"schema":import_schema}}}
            paths.setdefault(path,{})[verb.lower()]=op
    return jsonify(openapi="3.1.0",info={"title":"GPUQ","version":"2"},paths=paths)


@bp.post("/tensorboard")
def tensorboard_import():
    import tempfile
    from pathlib import Path
    from tensorboard.backend.event_processing.event_file_loader import LegacyEventFileLoader
    file=request.files.get("file")
    require(file is not None,"event file required")
    data={k:request.form.get(k,"") for k in ("project","experiment","protocol")}
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/"events.out.tfevents.import"
        file.save(path)
        try:
            require(any(e.WhichOneof("what") not in (None, "file_version", "source_metadata")
                        for e in LegacyEventFileLoader(str(path)).Load()), "no TensorBoard events")
            data.update(scalar_result(read_scalars(accumulator(path))))
            raw = path.read_bytes()
            data["event_sha256"] = hashlib.sha256(raw).hexdigest()
        except Exception as exc:
            raise ValueError("invalid or empty TensorBoard event file") from exc
    return store_import(data, raw)


def read_scalar_log(stage,job):
    """Read current progress without introducing another remote polling thread."""
    if not job.log_path:
        return
    server=Server.query.filter_by(name=job.server_name).first()
    if not server:return
    try:
        tail=ssh_manager.read_remote_file(server,job.log_path,tail=150)
    except Exception:
        return
    from job_progress import parse_job_progress, apply_job_progress
    observed = parse_job_progress(tail)
    apply_job_progress(job, {k:observed[k] for k in ("progress_current","progress_total") if k in observed})
    samples=[]
    for line in tail.splitlines():
        if not line.startswith("GPUQ_METRIC "):continue
        try:
            event=json.loads(line.removeprefix("GPUQ_METRIC "))
            if not isinstance(event,dict):continue
            step=event.get("step")
            for name,value in event["metrics"].items():
                if isinstance(name,str) and 0<len(name)<=256 and finite(step) and finite(value):
                    samples.append({"job_id":job.id,"name":name,"step":step,"value":value})
        except (ValueError,KeyError,AttributeError):
            continue
    if samples:
        from sqlalchemy.dialects.sqlite import insert
        stmt=insert(Scalar)
        db.session.execute(stmt.on_conflict_do_update(index_elements=["job_id","name","step"],
            set_={"value":stmt.excluded.value},where=Scalar.value!=stmt.excluded.value),samples)
