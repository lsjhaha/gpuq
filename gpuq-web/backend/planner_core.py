"""Pure, side-effect-free batch placement. All times are seconds from the snapshot."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations, islice
import time
from math import comb


@dataclass
class Request:
    id: int
    count: int
    # Compatible physical cards per host, including cards currently busy.
    hosts: dict
    delay: int = 0
    age: int = 0
    contiguous: bool = False
    duration: int = 0
    bound: int = 0
    limits: tuple = ()
    priority: int = 0
    reason: str = ""
    confidence: str = "unknown"
    name: str = ""


@dataclass
class Plan:
    placements: dict = field(default_factory=dict)
    reservations: dict = field(default_factory=dict)
    guards: dict = field(default_factory=dict)
    deadlines: dict = field(default_factory=dict)
    forecast: dict = field(default_factory=dict)
    baseline: dict = field(default_factory=dict)
    engine: str = "idle"
    elapsed_ms: int = 0
    fallback_reason: str = ""
    candidate_count: int = 0
    solver_candidates: int = 0
    wait_reasons: dict = field(default_factory=dict)
    before: int = 0
    after: int = 0


def options(job, available):
    """Enumerate gangs on one host. Bound enumeration on unusually large hosts."""
    k = job.count
    for host, compatible in job.hosts.items():
        ids = sorted(set(compatible) & available.get(host, set()))
        if k < 1 or len(ids) < k:
            continue
        if job.contiguous:
            for i in range(len(ids)-k+1):
                if ids[i+k-1] == ids[i]+k-1:
                    yield host, tuple(ids[i:i+k])
        else:
            yield from ((host, ids) for ids in islice(combinations(ids, k), 96))


def fragmentation(cards, demand):
    # Weighted number of stranded GPU slots for the observed gang sizes.
    return sum(weight * (len(ids) % size) for host, ids in cards.items()
               for size, weight in demand.get(host, {}).items() if size > 1)


def _greedy(jobs, free, caps, choices):
    left = {h:set(g) for h,g in free.items()}
    budget = dict(caps)
    picks = {}
    for j in jobs:
        if any(budget[key] <= 0 for key in j.limits):
            continue
        for host, ids in choices.get(j.id, ()):
            if left[host].issuperset(ids):
                picks[j.id] = host, ids
                left[host].difference_update(ids)
                for key in j.limits:
                    budget[key] -= 1
                break
    return picks


def _first(job, clock, taken):
    """Earliest possible gang. Unknown external release times never become free."""
    best = None
    for host, allowed in job.hosts.items():
        times = {i:clock[host][i] for i in allowed if i in clock.get(host,{}) and (host,i) not in taken}
        if len(times)<job.count:
            continue
        if job.contiguous:
            groups = _chunks(sorted(times),job.count,True)
        else:
            groups = [tuple(sorted(times,key=lambda i:(times[i],i))[:job.count])]
        for ids in groups:
            candidate = (max(job.delay,max(times[i] for i in ids)),len(times),host,tuple(sorted(ids)))
            if best is None or candidate < best:
                best = candidate
    return best


def _limit_available(calendar, keys, caps, eta, duration):
    # A configured limit applies to concurrent reservations. An unknown
    # finish is not an invitation to schedule another user of the same slot.
    start = eta or 0
    end = start+duration if eta is not None and duration else float("inf")
    for key in keys:
        busy = 0
        changes = []
        for begin, finish in calendar[key]:
            if finish<=start or begin>=end:
                continue
            if begin<=start:
                busy += 1
            else:
                changes.append((begin,1))
            changes.append((finish,-1))
        if busy>=caps[key]:
            return False
        for _,change in sorted(changes):
            busy += change
            if busy>=caps[key]:
                return False
    return True


def _chunks(ids, count, contiguous):
    if contiguous:
        for i in range(len(ids)-count+1):
            if ids[i+count-1]-ids[i]==count-1:
                yield tuple(ids[i:i+count])
    else:
        yield from combinations(ids,count)


def _candidates(jobs, free, guards, caps, protected, costs, plan):
    """Keep exact first-fit incumbents while bounding the SAT model size.

    Materializing every combination first is expensive for 100x8 fleets.
    Rank hosts first, then lazily sample groups across hosts. Include the
    greedy assignment even if it is on an otherwise unsampled host.
    """
    domains = {}
    raw = 0
    for job in jobs:
        options = []
        for host,allowed in job.hosts.items():
            ids = free.get(host,set()).intersection(allowed)
            if len(ids)<job.count:
                continue
            usable = []
            for i in sorted(ids):
                owner,eta = guards.get((host,i),(job.id,None))
                if owner==job.id or (eta and job.bound and job.bound+60<=eta):
                    usable.append(i)
            count = (sum(1 for _ in _chunks(usable,job.count,True)) if job.contiguous
                     else comb(len(usable),job.count))
            raw += count
            n = len(free[host])
            penalty = costs[host][n-job.count]-costs[host][n]
            options.append(((penalty,n-job.count,host),host,ids,usable,count))
        domains[job.id] = sorted(options)
    plan.candidate_count = raw

    def incumbent(baseline):
        left = {h:set(ids) for h,ids in free.items()}
        budget = caps.copy()
        result = {}
        for job in jobs:
            if any(budget[k]<=0 for k in job.limits):
                continue
            opts = domains[job.id]
            if baseline:
                opts = sorted(opts,key=lambda o:(len(o[2]),o[1]))
            for _,host,all_ids,usable,_ in opts:
                if baseline and protected.get(host,job.id)!=job.id:
                    continue
                candidates = left[host].intersection(all_ids if baseline else usable)
                ids = next(_chunks(sorted(candidates),job.count,job.contiguous),None)
                if ids:
                    result[job.id] = host,ids
                    left[host].difference_update(ids)
                    for key in job.limits:
                        budget[key]-=1
                    break
        return result

    plan.baseline = incumbent(True)
    picks = incumbent(False)
    choices = {}
    eligible = sum(any(o[-1] for o in opts) for opts in domains.values())
    # Leave headroom for solving within the RPC timeout on dense queues.
    budget = max(1,min(32,720//max(1,eligible))) if raw>3500 else None
    for job in jobs:
        hosts = [(host,ids) for _,host,_,ids,count in domains[job.id] if count]
        if budget is None:
            choices[job.id] = [(host,cards) for host,ids in hosts
                               for cards in _chunks(ids,job.count,job.contiguous)]
            continue
        selected = [picks[job.id]] if job.id in picks else []
        # Deterministically rotate the overflow hosts so independent jobs
        # do not all send the same subset. Preserve the most compact host.
        if len(hosts)>budget:
            offset = job.id % len(hosts)
            hosts = [hosts[0]] + [h for h in hosts[offset:]+hosts[:offset] if h!=hosts[0]]
        pending = [(host,_chunks(ids,job.count,job.contiguous)) for host,ids in hosts]
        while pending and len(selected)<budget:
            more = []
            for host,it in pending:
                cards = next(it,None)
                if cards:
                    if picks.get(job.id)!=(host,cards):
                        selected.append((host,cards))
                    if len(selected)==budget:
                        break
                    more.append((host,it))
            pending = more
        choices[job.id] = selected
    plan.solver_candidates = sum(map(len,choices.values()))
    return choices,picks


def schedule(jobs, free, releases, demand, caps, solve=None, protected=None, horizon=900):
    """One rolling horizon. The caller supplies already ranked jobs and hard limits."""
    tick = time.monotonic()
    plan = Plan()
    protected = protected or {}
    clock = {h:{**releases.get(h,{}),**dict.fromkeys(ids,0)} for h,ids in free.items()}
    active = [j for j in jobs if j.count>0 and not j.reason and all(caps[k]>0 for k in j.limits)]
    ready = [j for j in active if not j.delay]
    # Preserve bounded starvation protection for gangs without a usable ETA.
    owners = {v:k for k,v in protected.items()}
    taken = set()
    calendar = defaultdict(list)
    for j in sorted(active,key=lambda j:j.id not in owners):
        if j.count < 2 or j.delay>horizon:
            continue
        host = owners.get(j.id)
        if host and host in j.hosts:
            best = _first(j,{host:clock.get(host,{})},taken)
            if best is None:
                # A short, expiring hold on only the required seats, never the whole host.
                gang = next(options(j,{host:set(j.hosts[host])}),None)
                if gang:
                    ids = gang[1]
                    if not j.contiguous:
                        ids = tuple(sorted(j.hosts[host],key=lambda i: (i not in free[host],i))[:j.count])
                    best = (None,0,host,ids)
        else:
            best = _first(j,clock,taken)
            if not best or best[0]==0 or best[0]>horizon:
                continue
            # Do not keep an uncertain forecast alive forever.
            if not j.delay and j.age>=1800:
                continue
        if not best:
            continue
        eta,_,h,ids = best
        if not _limit_available(calendar,j.limits,caps,eta,j.bound or j.duration):
            plan.wait_reasons[j.id] = "reservation_limit"
            continue
        for key in j.limits:
            finish = eta+(j.bound or j.duration) if eta is not None and (j.bound or j.duration) else float("inf")
            calendar[key].append((eta or 0, finish))
        plan.reservations[j.id] = (h,ids,eta)
        for i in ids:
            taken.add((h,i))
            plan.guards[h,i] = (j.id,eta)
    def cost(h, count):
        return sum(w*(count % size) for size,w in demand.get(h,{}).items() if size>1)
    costs = {h:[cost(h,n) for n in range(len(ids)+1)] for h,ids in free.items()}
    choices,picks = _candidates(ready,free,plan.guards,caps,protected,costs,plan)
    # Weighted capacity, then the ranked queue, then retained 2/4/8-card groups.
    eligible = [j for j in ready if choices[j.id]]
    weights = {}
    for rank,j in enumerate(eligible):
        bonus = max(-15,min(30,j.priority+j.age//3600))
        weights[j.id] = j.count*10000 + (len(eligible)-rank)*25 + 500*bonus

        # A gang waiting 30 min or more should win an equal-card tie
        # against fresh small jobs. Its existing bounded hold still expires.
        if j.count>=2 and j.age>=1800:
            weights[j.id] += min(6000,(j.age//1800)*1500)
    plan.engine = "best-fit" if ready else "idle"
    if eligible and not solve:
        plan.fallback_reason = "solver_unavailable"
    if eligible and solve:
        # Candidate ids and scores only. No commands, paths, credentials or job names.
        rows = [(j.id,weights[j.id],j.limits,choices[j.id]) for j in eligible]
        result = solve(rows,caps,costs)
        if result is None:
            plan.fallback_reason = getattr(solve,"last_reason","") or "no_solution"
        elif (not isinstance(result,(list,tuple)) or
              not all(isinstance(row,(list,tuple)) and len(row)==2 and
                      type(row[0]) is int and row[0] in choices and
                      type(row[1]) is int and 0<=row[1]<len(choices[row[0]]) for row in result)
              or len({row[0] for row in result})!=len(result)):
            plan.fallback_reason = "invalid_solution"
        else:
            selected = {key:choices[key][idx] for key,idx in result}
            # Validate even a successful solver response before using it.
            checked = _greedy(eligible,free,caps,{key:[v] for key,v in selected.items()})
            def value(selection):
                occupied = Counter()
                for h,ids in selection.values():
                    occupied[h] += len(ids)
                return sum(weights[k] for k in selection)-sum(costs[h][len(ids)-occupied[h]]
                                                             for h,ids in free.items())
            if checked==selected and value(checked)>=value(picks):
                picks = checked
                plan.engine = "CP-SAT"
            else:
                plan.fallback_reason = "invalid_solution" if checked!=selected else "incumbent_better"
    left = {h:set(g) for h,g in free.items()}
    for j in ready:
        if j.id not in picks:
            continue
        h,ids = picks[j.id]
        for i in ids:
            owner,eta = plan.guards.get((h,i),(j.id,None))
            if owner!=j.id:
                plan.deadlines[j.id] = min(eta,plan.deadlines.get(j.id,eta))
            if j.duration or j.bound:
                clock[h][i] = j.bound or j.duration
            else:
                clock[h].pop(i,None)
        left[h].difference_update(ids)
    plan.placements = picks
    # Forecast-only calendar: do not double-book a predicted slot or promise a
    # start on a resource with no release estimate.
    for j in sorted(active,key=lambda j:j.id not in plan.reservations):
        if j.id in picks:
            plan.forecast[j.id] = (*picks[j.id],0)
            continue
        if j.id in plan.wait_reasons:
            continue
        slot = plan.reservations.get(j.id)
        if slot is None:
            first = _first(j,clock,set())
            if not first:
                continue
            eta,_,h,ids = first
            if not eta:
                continue
        else:
            h,ids,eta = slot
        plan.forecast[j.id] = h,ids,eta
        for i in ids:
            if eta is not None and j.duration:
                clock[h][i] = eta+j.duration
            else:
                clock[h].pop(i,None)
    plan.before = fragmentation(free,demand)
    plan.after = fragmentation(left,demand)
    plan.elapsed_ms = round((time.monotonic()-tick)*1000)
    return plan
