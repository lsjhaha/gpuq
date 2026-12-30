"""Isolate OR-Tools from TensorBoard's protobuf runtime and bound RPC latency."""
import json
from importlib.util import find_spec
import os
from pathlib import Path
import select
import subprocess
import sys
import threading
import time


def solve(rows, caps, costs):
    from ortools.sat.python import cp_model
    from collections import defaultdict
    model = cp_model.CpModel()
    cards, limits, hosts = defaultdict(list), defaultdict(list), defaultdict(list)
    objective, result = [], []
    for job_id, score, keys, choices in rows:
        flags = []
        for pos,(host, ids) in enumerate(choices):
            flag = model.new_bool_var("")
            flags.append(flag)
            result.append((job_id,pos,flag))
            for i in ids:
                cards[host,i].append(flag)
            hosts[host].append(len(ids)*flag)
            # Stable tie break in favour of best fit and lower card indices.
            objective.append((score-min(pos,20))*flag)
            for key in keys:
                limits[key].append(flag)
        model.add_at_most_one(flags)
    for flags in cards.values():
        model.add_at_most_one(flags)
    for key, flags in limits.items():
        model.add(sum(flags)<=caps[key])
    for host, terms in hosts.items():
        table = costs[host]
        left = model.new_int_var(0,len(table)-1,"")
        model.add(left == len(table)-1-sum(terms))
        loss = model.new_int_var(0,max(table),"")
        model.add_element(left,table,loss)
        objective.append(-loss)
    model.maximize(sum(objective))
    engine = cp_model.CpSolver()
    engine.parameters.max_time_in_seconds = 0.20
    engine.parameters.num_search_workers = 1
    engine.parameters.random_seed = 1
    status = engine.solve(model)
    if status not in (cp_model.OPTIMAL,cp_model.FEASIBLE):
        return None
    return [(key,pos) for key,pos,flag in result if engine.value(flag)]


class Worker:
    """One process per scheduler. On startup, failure or timeout use safe best-fit."""
    def __init__(self):
        self.proc = None
        self.retry = 0
        self.last_reason = ""
        self.lock = threading.Lock()
        self.ready = False

    def start(self):
        if self.proc and self.proc.poll() is None or time.monotonic()<self.retry:
            return
        if self.proc is not None:
            self.close()
        self.retry = time.monotonic()+60
        # Windows select() cannot poll ordinary pipes. The desktop package
        # uses the built-in best-fit planner without starting a child process.
        if sys.platform == "win32":
            return
        env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        private = Path(env.get("GPUQ_V2_STATE",Path.home()/".local/state/gpuq-v2"))/"planner-packages"
        private = private.expanduser().resolve()
        if (private / "ortools").is_dir():
            env["PYTHONPATH"] = str(private)
        elif find_spec("ortools") is None:
            return
        self.proc = subprocess.Popen([sys.executable,"-u",__file__],stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE,env=env,bufsize=0)
        self.ready = False

    def close(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()
            self.proc.stdin.close()
            self.proc.stdout.close()
            self.proc = None
        self.ready = False

    def __call__(self,rows,caps,costs):
        self.last_reason = ""
        if sum(len(row[-1]) for row in rows)>3500:
            self.last_reason = "candidate_limit"
            return None
        with self.lock:
            try:
                self.start()
                if self.proc is None:
                    self.last_reason = "solver_unavailable"
                    return None
                pipe = self.proc.stdout
                if not self.ready:
                    if not select.select([pipe],[],[],0)[0]:
                        self.last_reason = "warming_up"
                        return None
                    if pipe.readline()!=b"ready\n":
                        self.last_reason = "worker_failure"
                        self.close()
                        return None
                    self.ready = True
                payload = memoryview(json.dumps([rows,caps,costs]).encode()+b"\n")
                deadline = time.monotonic()+0.45
                os.set_blocking(self.proc.stdin.fileno(),False)
                while payload:
                    if not select.select([],[self.proc.stdin],[],max(0,deadline-time.monotonic()))[1]:
                        self.last_reason = "timeout"
                        self.close()
                        return None
                    n = self.proc.stdin.write(payload)
                    if n:
                        payload = payload[n:]
                if select.select([pipe],[],[],max(0,deadline-time.monotonic()))[0]:
                    result = json.loads(pipe.readline())
                    if result is None:
                        self.last_reason = "no_solution"
                    return result
                self.last_reason = "timeout"
                self.close()
            except (OSError,ValueError):
                self.last_reason = "worker_failure"
                self.close()
            return None


if __name__=="__main__":
    from ortools.sat.python import cp_model
    print("ready",flush=True)
    for line in sys.stdin:
        print(json.dumps(solve(*json.loads(line))),flush=True)
