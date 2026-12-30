"""Opt-in workflow rules. No changes to the scheduler or to external publications."""
import operator
import re
import shlex
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from flask import current_app
from config import MODE

from models import db, Server
from portability import resolve_server_path
from ssh_manager import ssh_manager


class RunControl(db.Model):
    """Only runs with a failure policy create a durable circuit breaker."""
    __tablename__ = "workflow_control"
    run_id = db.Column(db.Integer, db.ForeignKey("run.id"), primary_key=True)
    reason = db.Column(db.Text, default="")
    failures = db.Column(db.JSON, default=dict)


OPS = {">":operator.gt, ">=":operator.ge, "<":operator.lt, "<=":operator.le,
       "==":operator.eq, "!=":operator.ne}


def validate_rules(plan, require, finite):
    policy = plan.get("autopilot", {})
    require(isinstance(policy,dict) and not set(policy)-{"max_in_flight","pause_after_failures"},
            "invalid autopilot policy")
    for field,value in policy.items():
        require(type(value) is int and 1<=value<=1000, f"invalid autopilot.{field}")
    for name,spec in plan["stages"].items():
        if spec.get("when")=="checkpoint":
            sources = {ref.split(".")[0] for ref in spec.get("inputs",{}).values()}
            require(sources and sources==set(spec.get("needs",[])),
                    "checkpoint stages need declared inputs from every dependency")
        if "condition" in spec:
            rule = spec["condition"]
            require(isinstance(rule,dict) and set(rule)=={"stage","metric","op","value"}
                    and rule["stage"] in spec.get("needs",[]) and rule["op"] in OPS
                    and isinstance(rule["metric"],str) and rule["metric"].strip() and finite(rule["value"])
                    and spec.get("when")!="checkpoint","invalid completed-stage metric condition")
        if "retry" in spec:
            retry = spec["retry"]
            require(isinstance(retry,dict) and not set(retry)-{"max_retries","exit_codes","resume_from"}
                    and type(retry.get("max_retries")) is int and 1<=retry["max_retries"]<=3
                    and isinstance(retry.get("exit_codes"),list) and retry["exit_codes"]
                    and all(type(code) is int and 1<=code<=255 for code in retry["exit_codes"]),
                    "retry requires max_retries (1..3) and explicit failure exit_codes")
            if "resume_from" in retry:
                require(retry["resume_from"] in spec.get("outputs",{}) and "GPUQ_RESUME_FROM" in spec["command"],
                        "retry.resume_from requires a declared output and GPUQ_RESUME_FROM in command")


def record_failure(run,stage,job):
    threshold = run.plan.get("autopilot",{}).get("pause_after_failures")
    if not threshold:
        return
    control = db.session.get(RunControl,run.id)
    if control is None:
        control = RunControl(run_id=run.id, failures={})
        db.session.add(control)
    # A single batch can contain unrelated stages and unrelated error types.
    text = job.last_error or ""
    kind = next((tag for tag in ("out of memory","stale file handle","no space left","permission denied")
                 if tag in text.lower()),None)
    if not kind:
        klass = re.search(r'\b[\w.]+(?:Error|Exception)\b',text)
        kind = klass[0] if klass else (job.failure_stage or "exit")
    group = f"{stage.name} · {kind} · exit {job.exit_code}"
    failures = dict(control.failures or {})
    failures[group] = failures.get(group,0)+1
    control.failures = failures
    if failures[group]>=threshold and not control.reason:
        control.reason = f"{group} 同类失败 {failures[group]} 次，暂停释放新分支"


def admission(run,busy):
    config = run.plan.get("autopilot") or {}
    if not config:
        return ""
    breaker = db.session.get(RunControl,run.id) if config.get("pause_after_failures") else None
    if breaker and breaker.reason:
        return breaker.reason
    limit = config.get("max_in_flight",config.get("pause_after_failures"))
    if limit and busy>=limit:
        return f"等待本批空位（上限 {limit}）"
    return ""


def _probe(server,remote):
    file=shlex.quote(remote)
    marker=shlex.quote(remote+".ready")
    cmd=f"test -f {file} && test -s {file} && test -r {file} && test -f {marker}"
    try:
        return ssh_manager.execute(server,cmd,timeout=5)[0]==0
    except Exception:
        return False


def verified(server_name,path):
    """Probe an immutable file and its publisher marker off the scheduler thread."""
    server=Server.query.filter_by(name=server_name).first()
    if not server or server.status=="offline":
        return False
    remote=resolve_server_path(server,path)
    if MODE=="sandbox":
        from sandbox import object_file
        return (object_file(remote).is_file() and object_file(remote).stat().st_size>0
                and object_file(remote+".ready").is_file())
    state=current_app.extensions.get("checkpoint_probes")
    if state is None:
        state=current_app.extensions["checkpoint_probes"]=(
            ThreadPoolExecutor(max_workers=3,thread_name_prefix="gpuq-checkpoint"),{})
    pool,pending=state
    key=(server.name,server.host,server.port,remote)
    if key in pending:
        if not pending[key].done():
            return None
        result=pending[key].result()
        # The writer guarantees an immutable path for this attempt. Keep
        # successful results while any sibling checkpoints are outstanding.
        if not result:
            pending.pop(key)
        return result
    # Discard orphaned results (e.g. a producer completed before the check).
    if len(pending)>=1024:
        for old in list(pending):
            if pending[old].done():
                pending.pop(old)
                break
        else:
            return None
    snapshot=SimpleNamespace(**{c.name:getattr(server,c.name) for c in server.__table__.columns})
    pending[key]=pool.submit(_probe,snapshot,remote)
    return None


def checkpoint_sources(spec,parents,plan,Job,checks):
    # Snapshot paths for this evaluation attempt. Never mutate the producer.
    parents=dict(parents)
    ready=True
    for ref in set(spec["inputs"].values()):
        key,output=ref.split(".")
        src=parents[key]
        if src.state=="completed":
            continue
        if src.state!="running" or not src.job_id or not src.attempts:
            return None
        job=db.session.get(Job,src.job_id)
        if not job or job.status!="running":
            return None
        server=job.assigned_server or job.server_name
        path=src.attempts[-1]["output_dir"]+"/"+plan["stages"][key]["outputs"][output]
        if (server,path) not in checks:
            checks[server,path]=verified(server,path)
        if not checks[server,path]:
            ready=False
            continue
        parents[key]=SimpleNamespace(job_id=src.job_id,state=src.state,attempts=src.attempts,
            artifacts={**(src.artifacts or {}),output:{"path":path,"server":server,"ready":True}})
    return parents if ready else None


def consider_retry(run,stage,job):
    if stage.state!="failed":
        return
    rule=run.plan["stages"][stage.name].get("retry")
    if (not rule or not job.started_at or job.cleanup_warning
            or job.exit_code not in rule["exit_codes"] or not stage.attempts or len(stage.attempts)>rule["max_retries"]):
        record_failure(run,stage,job)
        return
    if rule.get("resume_from"):
        output=run.plan["stages"][stage.name]["outputs"][rule["resume_from"]]
        path=stage.attempts[-1]["output_dir"]+"/"+output
        server=job.assigned_server or job.server_name
        valid=verified(server,path)
        if valid is None:
            stage.state,stage.message="verifying","正在核验续训文件"
            return
        if not valid:
            record_failure(run,stage,job)
            stage.message=(stage.message or "")+" · 续训文件未确认，停止自动重试"
            return
        extra={"resume":{"path":path,"server":server}}
    else:
        extra={}
    record_failure(run,stage,job)
    previous={**stage.attempts[-1],"automatic_retry":True,"exit_code":job.exit_code,**extra}
    stage.attempts=[*stage.attempts[:-1],previous]
    stage.job_id,stage.state,stage.message=None,"pending","等待自动重试"
    stage.results,stage.artifacts={},{}
