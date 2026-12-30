"""Operational telemetry. Fleet history never waits on or writes to the job ledger."""
import datetime as dt
import json
import logging
import queue
import sqlite3
import threading
import time
import zlib
from collections import Counter, defaultdict
from contextlib import closing

from flask import Blueprint, current_app, request, jsonify, abort
from sqlalchemy import event, inspect, func

from config import DATA_DIR
from models import Job, Server, db

bp = Blueprint("operations", __name__, url_prefix="/api/v2/ops")
log = logging.getLogger(__name__)


class Change(db.Model):
    __tablename__ = "job_changes"
    id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(db.Integer, nullable=False)
    project = db.Column(db.String(256), nullable=False)
    status = db.Column(db.String(32), nullable=False)
    server = db.Column(db.String(128))
    at = db.Column(db.DateTime, nullable=False)


@event.listens_for(Job, "after_insert")
@event.listens_for(Job, "after_update")
def on_change(mapper, connection, job):
    # The cursor commits and rolls back together with its job.
    if inspect(job).pending or any(inspect(job).attrs[k].history.has_changes() for k in ("status","paused")):
        connection.execute(Change.__table__.insert().values(job_id=job.id, project=job.queue or "default",
            status="paused" if job.status=="queued" and job.is_paused() else job.status,
            server=job.assigned_server, at=dt.datetime.utcnow()))


@bp.get("/changes")
def changes():
    head = db.session.query(func.max(Change.id)).scalar() or 0
    since = request.args.get("since",type=int)
    if "since" in request.args and (since is None or since<0 or since>head):
        return jsonify(error="invalid cursor; request the latest cursor without since"),400
    if since is None:
        return jsonify(revision=head,events=[],more=False)
    q = Change.query.filter(Change.id>since,Change.id<=head)
    if request.args.get("project"):
        q=q.filter(Change.project==request.args["project"])
    if request.args.get("events"):
        q=q.filter(Change.status.in_(request.args["events"].split(",")[:16]))
    rows=q.order_by(Change.id).limit(201).all()
    return jsonify(revision=rows[199].id if len(rows)>200 else head,more=len(rows)>200,
        events=[dict(id=r.job_id,project=r.project,status=r.status,server=r.server,at=r.at.isoformat()+"Z") for r in rows[:200]])


def record_plan(frame):
    worker = current_app.extensions.get("ops_history")
    if worker:
        try:
            worker.pending.put_nowait(frame)
        except queue.Full:
            worker.dropped+=1


class History:
    def __init__(self,inventory,path):
        self.inventory=inventory
        self.path=path
        self.stop=threading.Event()
        self.pending=queue.Queue(64)
        self.thread=threading.Thread(target=self.run,name="gpuq-telemetry",daemon=True)
        self.last=None
        self.dropped=0
        self.error=False

    def init(self,d):
        d.execute("PRAGMA journal_mode=WAL")
        d.executescript("""
          CREATE TABLE IF NOT EXISTS reservations(job INTEGER PRIMARY KEY,host TEXT,at INTEGER);
          CREATE TABLE IF NOT EXISTS frames(at TEXT PRIMARY KEY,payload BLOB);
          CREATE TABLE IF NOT EXISTS samples(t INTEGER,host TEXT,owned INTEGER,external INTEGER,
              idle INTEGER,other INTEGER,util INTEGER,n INTEGER,PRIMARY KEY(t,host));
          CREATE TABLE IF NOT EXISTS ticks(hour INTEGER,engine TEXT,reason TEXT,trigger TEXT,
              ticks INTEGER,gain INTEGER,split INTEGER,PRIMARY KEY(hour,engine,reason,trigger));
        """)

    def sample(self,d,now):
        for h in self.inventory.snapshot():
            if h.get("stale") or h["status"]!="online" or not h.get("schedule_enabled",True):
                continue
            cards=h["gpus"]
            states=Counter(g.get("availability") if not g.get("process_error") else "unknown" for g in cards)
            owned=states["reserved"]+states["busy_gpuq"]
            ext=states["busy_external"]
            idle=states["available"]
            d.execute("INSERT OR IGNORE INTO samples VALUES(?,?,?,?,?,?,?,?)",
                (now//60*60,h["server"],owned,ext,idle,len(cards)-owned-ext-idle,
                 sum(int(g.get("util") or 0) for g in cards),len(cards)))

    def save(self,d,f):
        at=f["at"]
        hour=int(dt.datetime.fromisoformat(at.replace("Z","+00:00")).timestamp())//3600*3600
        gain=f["proposal"]["gpus"]-f["baseline"]["gpus"]
        split=int(any(j.get("reason")=="split" for j in f["jobs"]))
        d.execute("""INSERT INTO ticks VALUES(?,?,?,?,1,?,?) ON CONFLICT(hour,engine,reason,trigger)
            DO UPDATE SET ticks=ticks+1,gain=gain+excluded.gain,split=split+excluded.split""",
            (hour,f["engine"],f.get("fallback_reason") or "",f["trigger"],gain,split))
        if f["mode"]=="active":
            d.executemany("INSERT OR IGNORE INTO reservations VALUES(?,?,?)",
                [(j["id"],j["server"],int(dt.datetime.fromisoformat(at.replace("Z","+00:00")).timestamp()))
                 for j in f["jobs"] if j["action"]=="reserve" and j["server"]])
        signature=(f["mode"],f.get("fallback_reason"),f["queued"],f.get("paused_count"),
                   [(h["server"],h.get("status"),h["indices"],h["available"]) for h in f["hosts"]],
                   [(j["id"],j["server"],j["gpus"],j["action"],j.get("reason"),j.get("candidates"))
                    for j in f["jobs"]+f["running"]])
        if signature!=self.last:
            payload=zlib.compress(json.dumps(f,ensure_ascii=False,separators=(",",":")).encode(),3)
            d.execute("INSERT OR IGNORE INTO frames VALUES(?,?)",(at,payload))
            self.last=signature

    @staticmethod
    def prune(d,now):
        cutoff=now-31*86400
        d.execute("DELETE FROM reservations WHERE at<?",(cutoff,))
        d.execute("DELETE FROM samples WHERE t<?",(cutoff,))
        d.execute("DELETE FROM ticks WHERE hour<?",(cutoff,))
        d.execute("DELETE FROM frames WHERE at<?",(dt.datetime.utcfromtimestamp(cutoff).isoformat(),))
        d.execute("DELETE FROM frames WHERE at <= (SELECT at FROM frames ORDER BY at DESC LIMIT 1 OFFSET 20000)")

    def run(self):
        while not self.stop.is_set():
            try:
                with closing(sqlite3.connect(self.path,timeout=2)) as d:
                    self.init(d)
                    self.initialized=True
                    next_sample=next_prune=0
                    while not self.stop.is_set():
                        try:
                            frame=self.pending.get(timeout=1)
                        except queue.Empty:
                            frame=None
                        now=int(time.time())
                        with d:
                            if frame:
                                self.save(d,frame)
                            if now>=next_sample:
                                self.sample(d,now)
                                next_sample=(now//60+1)*60
                            if now>=next_prune:
                                self.prune(d,now)
                                next_prune=now+3600
                        self.error=False
            except Exception:
                self.error=True
                log.exception("Telemetry unavailable; retrying independently of scheduling")
                self.stop.wait(20)


def start_history(app):
    worker=History(app.extensions["resource_inventory"],DATA_DIR/"operations.sqlite3")
    app.extensions["ops_history"]=worker
    worker.thread.start()
    return worker


def history_db():
    worker=current_app.extensions.get("ops_history")
    if not worker or not getattr(worker,"initialized",False) or not worker.path.exists():
        return None
    return sqlite3.connect(worker.path.resolve().as_uri()+"?mode=ro",uri=True,timeout=1)


@bp.get("/frames")
def frames():
    limit=min(80,max(1,request.args.get("limit",80,type=int)))
    before=request.args.get("before") or "9999"
    d=history_db()
    if not d:
        return jsonify(frames=[],more=False)
    with closing(d):
        rows=d.execute("SELECT payload FROM frames WHERE at<? ORDER BY at DESC LIMIT ?",(before,limit+1)).fetchall()
    return jsonify(frames=[json.loads(zlib.decompress(row[0])) for row in reversed(rows[:limit])],more=len(rows)>limit)


def summary(days):
    from workflow import PlacementEvent,Stage,Run
    from models import Tag,job_tags
    now=dt.datetime.utcnow()
    start=now-dt.timedelta(days=days)
    cutoff=int(start.replace(tzinfo=dt.timezone.utc).timestamp())
    groups=defaultdict(lambda:dict(hours=0,jobs=0,failed=0))
    experiments=defaultdict(lambda:dict(hours=0,jobs=0,failed=0))
    agents=defaultdict(lambda:dict(hours=0,jobs=0,failed=0))
    actors={k:v[6:] for k,v in db.session.query(job_tags.c.job_id,Tag.name)
            .join(Tag,Tag.id==job_tags.c.tag_id).filter(Tag.name.like("agent:%")).order_by(Tag.id)}
    waits=defaultdict(list)
    by_size=defaultdict(list)
    failures=Counter()
    rows=db.session.query(Job.id,Job.created_at,Job.started_at,Job.finished_at,Job.scheduled_after,Job.launch_hold_s,
        Job.queue,Job.assigned_gpus,Job.status,Job.last_error,Job.placement_mode,Job.allowed_servers).filter(
            Job.cpu_only==False,Job.started_at!=None,db.or_(Job.finished_at>=start,Job.finished_at==None))
    rows=rows.all()
    # Use indexed lookups on the jobs in the window. External imports can
    # have millions of stages and do not represent GPU time on this fleet.
    names={}
    keys=[r[0] for r in rows]
    for i in range(0,len(keys),500):
        for job,experiment in db.session.query(Stage.job_id,func.json_extract(Run.plan,"$.experiment")).join(
                Run,Run.id==Stage.run_id).filter(Stage.job_id.in_(keys[i:i+500])):
            if experiment:names[job]=experiment
    for key,created,began,end,after,hold,project,ids,status,err,mode,allowed in rows:
        n=len([i for i in (ids or "").split(",") if i.strip().isdigit()])
        project=project or "default"
        experiment=project+" / "+names[key] if key in names else "未关联实验"
        for g in (groups[project],experiments[experiment],agents[actors.get(key,"未标记")]):
            g["hours"]+=n*max(0,((end or now)-max(start,began)).total_seconds())/3600
            g["jobs"]+=1
            if status in ("failed","lost"):
                g["failed"]+=1
        if status in ("failed","lost"):
            failures[diagnosis(err,status)[0]]+=1
        if began>=start:
            from scheduler import parse_name_set
            scope="固定" if mode!="auto" else "仅一台" if len(parse_name_set(allowed))==1 else "可跨机"
            seconds=max(0,(began-max(created+dt.timedelta(seconds=hold or 0),after or created)).total_seconds())
            waits[scope].append(seconds)
            by_size[n].append(seconds)
    def times(v):
        from statistics import median
        import math
        return dict(count=len(v),median=round(median(v),1),p95=round(sorted(v)[math.ceil(len(v)*.95)-1],1),
                    long=sum(t>=3600 for t in v))
    axes=[]
    for k,v in sorted(by_size.items()):
        axes.append(dict(key=str(k)+" 卡",**times(v)))
    hosts=[]
    engines=Counter()
    fallback=Counter()
    split=ticks=gain=0
    reservations=Counter()
    d=history_db()
    if d:
        with closing(d):
            reserved=dict(d.execute("SELECT job,host FROM reservations WHERE at>=?",(cutoff,)))
            ids=list(reserved)
            for i in range(0,len(ids),500):
                for job,began,host,state in db.session.query(Job.id,Job.started_at,Job.assigned_server,Job.status).filter(
                        Job.id.in_(ids[i:i+500])):
                    reservations[("matched" if reserved[job]==host else "moved") if began else
                                 "waiting" if state=="queued" else "closed"]+=1
            bucket=3600 if days==1 else 86400
            for host,t,owned,ext,idle,other,util,n,minutes in d.execute("""SELECT host,
                ((t+28800)/?)*?-28800,sum(owned),sum(external),sum(idle),sum(other),
                sum(util),sum(n),count(*) FROM samples WHERE t>=? GROUP BY 1,2 ORDER BY 1,2""",(bucket,bucket,cutoff)):
                hosts.append(dict(server=host,t=t,owned=owned,external=ext,idle=idle,other=other,
                                  util=round(util/max(1,n),1),cards=n,minutes=minutes))
            for engine,reason,count,delta,frag in d.execute("""SELECT engine,reason,sum(ticks),sum(gain),sum(split)
                FROM ticks WHERE hour>=? GROUP BY engine,reason""",(cutoff//3600*3600,)):
                engines[engine]+=count
                if reason:fallback[reason]+=count
                split+=frag
                ticks+=count
                gain+=delta
    actual=Counter()
    for detail, in db.session.query(PlacementEvent.detail).filter(PlacementEvent.created_at>=start,
            func.json_extract(PlacementEvent.detail,'$.status')=='started'):
        if detail.get("trigger")=="handoff":actual["handoff"]+=1
        if detail.get("action")=="backfill":actual["backfill"]+=1
        if detail.get("engine"):actual["observed"]+=1
    worker=current_app.extensions.get("ops_history")
    def breakdown(groups):
        return [dict(project=k,**v) for k,v in sorted(groups.items(),key=lambda kv:-kv[1]["hours"])]
    return dict(days=days,at=now.isoformat()+"Z",samples=hosts,waits=axes,
        scope={k:times(v) for k,v in waits.items()},projects=breakdown(groups),
        experiments=breakdown(experiments),agents=breakdown(agents),reservations=reservations,
        engines=engines,fallback=fallback,split=split,ticks=ticks,delta=gain,failures=failures,actual=actual,
        dropped=worker.dropped if worker else 0,delayed=bool(worker and worker.error))


@bp.get("/summary")
def usage():
    days=request.args.get("days",7,type=int)
    if days not in (1,7,30):
        abort(400)
    cache=current_app.extensions.setdefault("ops_summary",{})
    entry=cache.get(days)
    if not entry or time.monotonic()-entry[0]>45:
        entry=cache[days]=(time.monotonic(),summary(days))
    return jsonify(entry[1])


def diagnosis(error,status):
    text=(error or "").lower()
    rules=[
        (("stale file handle","input/output error","read-only file system","no space left"),"存储异常","检查共享盘挂载和剩余空间，确认读写恢复后再继续"),
        (("cuda out of memory","cuda error: out of memory","outofmemoryerror"),"显存不足","检查同卡进程，降低 batch size 或提高最低显存要求"),
        (("modulenotfounderror","importerror","condaenv","conda environment"),"环境异常","比较环境指纹和依赖，必要时执行经验证的环境迁移"),
        (("connection reset","ssh","timed out","broken pipe"),"连接或超时","核对服务器会话和退出回执，再决定是否重试"),
        (("no such file","filenotfounderror"),"路径缺失","检查映射后的工作目录、输入文件与检查点"),
        (("assertionerror","typeerror","valueerror","syntaxerror","runtimeerror"),"程序异常","查看最后一段异常堆栈，修复后再重试")]
    for words,label,advice in rules:
        if any(w in text for w in words):
            return label,advice
    if status=="lost":
        return "退出回执缺失","先核查会话和日志，再检查是否有可恢复的检查点"
    if status=="running":
        return "等待重连","保留运行记录，等待机器恢复后核实进程"
    return "待诊断","读取日志末尾和退出码，排查启动脚本与运行环境"


@bp.get("/recovery")
def recovery():
    from models import ResourceLease
    offline={s.name:s for s in Server.query.filter(Server.status!="online")}
    rows=Job.query.filter(db.or_(
        db.and_(Job.status=="running",Job.assigned_server.in_(list(offline))),
        db.and_(Job.status=="queued",Job.preparation_status=="launching"),
        db.and_(Job.status.in_(["lost","failed"]),Job.finished_at>=dt.datetime.utcnow()-dt.timedelta(days=14))
    )).order_by(Job.finished_at.is_(None).desc(),Job.finished_at.desc()).limit(500).all()
    leases=Counter(key for key, in db.session.query(ResourceLease.job_id))
    incidents=Counter()
    clusters=Counter()
    items=[]
    for j in rows:
        label,advice=diagnosis(j.last_error,j.status)
        if j.status=="queued":label,advice="启动待确认","等待启动回执，禁止重复提交"
        server=j.assigned_server or j.server_name
        incidents[label]+=1
        fault_path=""
        if label in ("存储异常","路径缺失"):
            import re
            match=re.search(r"""(?:^|[\s'"])(/[^\s'":]+)""",j.last_error or "")
            # Group repeated faults by a shared path prefix. A missing error
            # path can only be attributed to the declared working directory.
            path=match[1] if match else (j.cwd or "")
            if path.startswith("/"):
                fault_path="/".join(path.rstrip("/").split("/")[:4])
                clusters[fault_path]+=1
        items.append(dict(id=j.id,name=j.name,server=server,fault_path=fault_path,category=label,advice=advice,status=j.status,
            error=(j.last_error or "")[:350],exit_code=j.exit_code,leases=leases[j.id],
            at=(j.finished_at or j.started_at or j.created_at).isoformat()+"Z"))
    return jsonify(offline=[dict(name=s.name,last_seen=s.last_seen.isoformat()+"Z" if s.last_seen else None)
                        for s in offline.values()],incidents=incidents,items=items,
                   clusters=[dict(path=k,count=n) for k,n in clusters.most_common(12) if k and n>1])


def stage_context(j):
    from workflow import Stage,Run
    s=Stage.query.filter_by(job_id=j.id).first()
    if not s or not s.attempts:
        return {},{},None
    attempt=s.attempts[-1]
    spec=db.session.get(Run,s.run_id).plan["stages"][s.name]
    return attempt,spec,s.id


@bp.get("/jobs/<int:key>/inspect")
def inspect_failure(key):
    import re,shlex
    from ssh_manager import ssh_manager
    from portability import resolve_server_path
    j=db.get_or_404(Job,key)
    server=Server.query.filter_by(name=j.assigned_server or j.server_name).first()
    if not server or server.status!="online":
        return jsonify(error="服务器离线或尚未分配，保留原状态"),409
    attempt,spec,stage=stage_context(j)
    result=dict(stage=stage,alive=None,exit_code=None,checkpoints=[],error=j.last_error or "")
    try:
        if j.screen_session:
            result["alive"]=ssh_manager.screen_exists(server,j.screen_session)
        if j.log_path:
            tail=ssh_manager.read_remote_file(server,j.log_path,tail=160)
            codes=re.findall(r"(?m)^\[gpuq-web\] exit_code:\s*(-?\d+)",tail)
            if codes:result["exit_code"]=int(codes[-1])
            for line in reversed(tail.splitlines()):
                if re.search(r"(?:[a-z]Error:|Exception:|Stale file handle|out of memory|No space left)",line,re.I):
                    result["error"]=line.strip()[:350]
                    break
        for name,path in spec.get("outputs",{}).items():
            if not re.search(r"checkpoint|ckpt|\.(pth|pt|safetensors)$",name+" "+path,re.I):
                continue
            full=resolve_server_path(server,attempt["output_dir"]+"/"+path)
            if ssh_manager.execute(server,"test -f "+shlex.quote(full)+" && test -s "+shlex.quote(full),timeout=6)[0]==0:
                result["checkpoints"].append(full)
    except Exception:
        return jsonify(error="远端检查未完成，保留原状态，请稍后重试"),503
    result["category"],result["advice"]=diagnosis(result["error"],j.status)
    return jsonify(result)


def longest(ids):
    best=run=0
    prev=None
    for i in sorted(set(ids)):
        run=run+1 if prev is not None and i==prev+1 else 1
        best=max(best,run)
        prev=i
    return best


@bp.post("/compatibility")
def compatibility():
    """Read-only checks. Always respect the requested host and input scopes."""
    import shlex
    from concurrent.futures import ThreadPoolExecutor
    from scheduler import parse_name_set
    from ssh_manager import ssh_manager
    from models import CondaMigration
    from portability import resolve_server_path
    raw=request.get_json(silent=True)
    if not isinstance(raw,dict):return jsonify(error="JSON object required"),400
    check=raw.get("probe") is True
    args=raw.copy()
    inputs=[]
    pinned=set()
    j=None
    if "job_id" in raw:
        if type(raw["job_id"]) is not int:return jsonify(error="invalid job_id"),400
        j=db.get_or_404(Job,raw["job_id"])
        args={k:getattr(j,k) for k in ("cwd","gpu_count","gpu_type","min_gpu_memory_mb","allowed_servers",
            "excluded_servers","conda_env","conda_fingerprint","conda_source_server","require_contiguous","cpu_only")}
        if j.placement_mode!="auto":
            args["allowed_servers"]=[j.requested_server or j.server_name]
            pinned=set(j.requested_gpu_list())
            args["gpu_count"]=len(pinned) or 1
        attempt,_,_=stage_context(j)
        inputs=[v["path"] for v in attempt.get("inputs",{}).values() if isinstance(v,dict) and v.get("path")]
        if attempt.get("output_dir"):args["output"]=attempt["output_dir"]
    else:
        args.pop("conda_fingerprint",None)
    cwd=args.get("cwd")
    count=args.get("gpu_count",1)
    memory=args.get("min_gpu_memory_mb") or 0
    paths=raw.get("paths",[])
    if not isinstance(paths,list) or len(paths)>32 or not isinstance(cwd,str) or not cwd.startswith("/") or type(count)!=int or count<0 or type(memory)!=int or memory<0:
        return jsonify(error="invalid cwd, gpu_count, paths or memory"),400
    if not j and count<1:return jsonify(error="gpu_count must be positive"),400
    if not all(isinstance(p,str) and p.startswith("/") and "\x00" not in p for p in [cwd,*paths,*inputs,args.get("output") or "/"]):
        return jsonify(error="all paths must be absolute"),400
    for field in ("gpu_type","conda_env","conda_source_server"):
        if args.get(field) and not isinstance(args[field],str):return jsonify(error="invalid "+field),400
    for field in ("allowed_servers","excluded_servers"):
        if args.get(field) is None:continue
        if not isinstance(args.get(field,""),(str,list)):return jsonify(error="invalid "+field),400
        if isinstance(args.get(field),list) and not all(isinstance(v,str) for v in args[field]):return jsonify(error="invalid "+field),400
    def names(key):
        value=args.get(key) or ""
        return set(value) if isinstance(value,list) else parse_name_set(value)
    allowed,denied=names("allowed_servers"),names("excluded_servers")
    kinds=(args.get("gpu_type") or "").lower().split("|")
    inv=current_app.extensions["resource_inventory"]
    hosts={h["server"]:h for h in inv.snapshot()}
    servers={s.name:s for s in Server.query.all()}
    env=args.get("conda_env")
    imports=(j.verify_imports or "") if j else ""
    mgr=current_app.extensions["conda_manager"]
    source=args.get("conda_source_server")
    reference=args.get("conda_fingerprint")
    if check and env and source and not reference and source in servers:
        try:reference=mgr.inspect_env(servers[source],env)["fingerprint"]
        except Exception:pass
    migrated={}
    if check and env and reference:
        for m in CondaMigration.query.filter_by(status="ready",env_name=env,source_fingerprint=reference).order_by(CondaMigration.id):
            migrated[m.target_server]=m.target_path
    # Release SQLAlchemy's read transaction before remote I/O.
    all_cards=bool(j and j.placement_mode!="auto" and (j.requested_gpus or j.gpus or "").lower()=="all")
    for server in servers.values():db.session.expunge(server)
    db.session.rollback()
    cpu=bool(j and args.get("cpu_only"))
    def examine(name):
        s=servers[name]
        h=hosts.get(name,{})
        cards=h.get("gpus",[])
        matching=[g for g in cards if any(k in g["name"].lower() for k in kinds)
                  and g["mem_total"]-g.get("resident_memory_mb",0)>=memory]
        ids=[g["gpu_index"] for g in matching if g.get("schedulable") and g["mem_total"]-g["mem_used"]>=memory]
        need=len(cards) if all_cards else count
        eligible=not ((allowed and name not in allowed) or name in denied)
        ready=bool(cpu or (len(ids)>=need>0 and pinned.issubset(ids) and
                       (not args.get("require_contiguous") or longest(ids)>=need)))
        item=dict(server=name,allowed=eligible,free=ids,contiguous=longest(ids),matched=len(matching),required=need,
                  ready=False,verified=False,cwd=resolve_server_path(s,cwd))
        if h.get("status")!="online" or h.get("stale"):reason="离线或数据过期"
        elif not h.get("schedule_enabled",True):reason="已禁用调度"
        elif not cpu and (need<=0 or len(matching)<need):reason="型号或显存不匹配"
        elif not eligible:reason="范围外，未探测"
        else:
            reason="硬件匹配，尚未验证路径和环境"
            if check:
                try:
                    tests=["test -d "+shlex.quote(item["cwd"])]
                    tests.extend("test -r "+shlex.quote(resolve_server_path(s,p)) for p in paths+inputs)
                    if args.get("output"):
                        # Probe the nearest existing parent. Never create a probe file.
                        out=shlex.quote(resolve_server_path(s,args["output"]))
                        tests.append('( p='+out+'; while [ ! -e "$p" ] && [ "$p" != / ]; do p=$(dirname -- "$p") || exit 1; done; test -d "$p" && test -w "$p" )')
                    for i,test in enumerate(tests):
                        if ssh_manager.execute(s,test,timeout=6)[0]:
                            item["reason"]="工作目录不可用" if not i else "输出目录不可写" if i>len(inputs+paths) else "输入或检查点不可读"
                            return item
                    if env:
                        if not reference:
                            item["reason"]="需指定可用的参考环境服务器"
                            return item
                        if mgr.inspect_env(s,migrated.get(name) or env,verify_imports=imports)["fingerprint"]!=reference:
                            item["reason"]="Conda 指纹不一致"
                            return item
                    item["verified"]=True
                    reason="检查通过"
                except Exception:
                    reason="路径或环境探测失败"
            if not ready:reason+=" · 当前卡组不足"
            item["ready"]=ready and item["verified"]
        item["reason"]=reason
        return item
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows=list(pool.map(examine,servers))
    return jsonify(servers=rows,compatible=[s["server"] for s in rows if s["verified"]],
                   ready=[s["server"] for s in rows if s["ready"]],unknown=sorted(allowed-set(servers)))
