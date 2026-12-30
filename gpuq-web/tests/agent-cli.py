"""Exercise the public agent CLI using a disposable HTTP sandbox."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.request
import uuid

root = Path(__file__).resolve().parents[1]
fleet = root/"scripts/gpuq-web"
url = os.environ["TEST_URL"].rstrip("/")
assert json.load(urllib.request.urlopen(url+"/api/v2/capabilities"))["mode"] == "sandbox"
env = dict(os.environ, GPUQ_V2_URL=url)
env.pop("GPUQ_WEB_API_URL",None)


def cli(*args, raw=False, fail=False, environment=env):
    p = subprocess.run([str(fleet), *map(str,args)],env=environment,text=True,capture_output=True,timeout=50)
    if fail:
        assert p.returncode and "Traceback" not in p.stderr, (args,p.returncode,p.stderr)
        return p.stderr
    assert p.returncode==0,(args,p.stderr)
    return p.stdout if raw else json.loads(p.stdout)


def post(path):
    return json.load(urllib.request.urlopen(urllib.request.Request(url+path,data=b'{}',
                          headers={"Content-Type":"application/json"}),timeout=15))


with tempfile.TemporaryDirectory() as tmp:
    path=Path(tmp)/"sweep.json"
    assert cli("--api-url",url,"capabilities",
               environment=dict(env,GPUQ_WEB_API_URL="http://127.0.0.1:1"))["mode"]=="sandbox"
    assert "TENSORBOARD_LOG_DIR" in cli("guide",raw=True)
    assert "TENSORBOARD_LOG_DIR" in cli("guide","--local",raw=True)
    for args in [("free","--json"),("mode","--json"),("jobs","--limit","2","--json"),
                 ("snapshot","--json"),("recommend","--gpus","1","--json"),
                 ("preflight","--cwd","/workspace","--json"),("groups",)]:
        cli(*args)
    cli("runs","99",fail=True)
    cli("lookup","nonexistent-"+uuid.uuid4().hex,fail=True)
    cli("submit","--server","cedar-02","--name","bad","--cwd","/workspace",
        "--command","true",fail=True)
    key="audit/sweep-"+uuid.uuid4().hex
    plan=cli("example")
    plan.update(project=key,protocol="audit",matrix={"seed":[2]})
    plan["stages"]["evaluate"]["when"]="manual"
    path.write_text(json.dumps(plan))
    assert cli("plan",path)["combinations"]==1
    run=cli("run",path,"--key",key)
    rid=run["id"]
    assert cli("lookup",key)["id"]==rid==cli("run",path,"--key",key)["id"]
    assert [r["id"] for r in cli("ledger","--project",key,"--protocol","audit")]==[rid]
    assert len(cli("runs","--project",key,"--protocol","audit"))==1
    for _ in range(80):
        r=cli("result",rid)
        train=next(s for s in r["stages"] if s["name"]=="train")
        if train["state"]=="completed":break
        time.sleep(1)
    assert train["state"]=="completed",train
    assert cli("explain",train["job_id"])["current"]["status"]=="completed"
    assert cli("evaluate",rid)["released"]
    assert not cli("evaluate",rid)["released"]
    for _ in range(60):
        progress=cli("progress",rid)
        if progress["states"]=={"completed":2}:break
        time.sleep(1)
    assert progress["states"]=={"completed":2},progress
    assert cli("progress",rid,"--since",progress["revision"],"--json")=={"unchanged":True}
    path.write_text(json.dumps(dict(project=key,protocol="audit",experiment="external",metrics={"rmse":0.0})))
    imported=cli("import",path,"--key",key+"/external")
    assert imported["stages"][0]["results"]["metrics"]=={"rmse":0}
    job=cli("submit","--auto","--name",key,"--cwd","/workspace","--command","true",
            "--allowed-servers","cedar-02","--launch-hold","3600","--json")
    jid=job["id"]
    assert cli("job",jid,"--json")["status"]=="queued"
    for op in ("pause","resume","cancel"):
        post(f"/api/jobs/{jid}/{op}")
    assert cli("job",jid,"--json")["status"]=="canceled"
print("PASS fleet and workflow commands, endpoint isolation, receipts, idempotency, staged training, manual evaluation, placement, conditional polling, import and job controls")
