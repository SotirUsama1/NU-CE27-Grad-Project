"""Digest of the T012 pilot: per run, each planner attempt, validator answer, retry, execution. Read-only."""
import json, sys
from pathlib import Path
sys.path[:0] = ["src", "."]
from benchmarks.planning import Dag, LOAD, UNLOAD, NAV, INSPECT, _box_id

def parse(raw):
    try:
        s = raw[raw.index("{"): raw.rindex("}") + 1]
        return json.loads(s)
    except Exception as exc:
        return {"_parse_error": str(exc)}

def plan_line(plan):
    if "_parse_error" in plan:
        return f"unparseable JSON ({plan['_parse_error'][:60]})"
    steps = plan.get("steps") or []
    if not steps:
        return f"no steps; infeasible_reason={plan.get('infeasible_reason')!r}"
    dag = Dag(steps)
    if dag.error:
        return f"{len(steps)} steps, not a DAG: {dag.error}"
    insp = [s for s in dag.steps if s.get("primitive_type") == INSPECT]
    parts = []
    nogroup = sum(1 for s in dag.steps if not s.get("affinity_group"))
    for load in [s for s in dag.steps if s.get("primitive_type") == LOAD]:
        box = dag.box_of(load) or f"?{load.get('target_node')}/{(load.get('params') or {}).get('item')}"
        g = load.get("affinity_group")
        later = [s for s in dag.steps if s is not load and load["step_key"] in dag.anc[s["step_key"]]
                 and (g is None or s.get("affinity_group") == g)]
        unl = [s.get("target_node") for s in later if s.get("primitive_type") == UNLOAD]
        trips = [s for s in later if s.get("primitive_type") == NAV]
        gated = any(i["step_key"] in dag.anc[t["step_key"]] for t in trips for i in insp)
        pick_gated = any(i["step_key"] in dag.anc[load["step_key"]] for i in insp)
        parts.append(f"{box}->{'/'.join(map(str, unl)) or '?'}[g={g}{', WAITS-inspect' if gated else ''}{', pickup-waits' if pick_gated else ''}]")
    loads = [s for s in dag.steps if s.get("primitive_type") == LOAD]
    serial = any(a["step_key"] in dag.anc[b["step_key"]] for a in loads for b in loads if a is not b)
    ins = ",".join(f"{i.get('target_node')}" for i in insp) or "none"
    return (f"{len(steps)} steps; cargo: {'; '.join(parts) or 'none'}; inspect@{ins}"
            + ("; cargo branches SERIAL" if serial else "") + (f"; {nogroup} steps without group" if nogroup else "")
            + (f"; infeasible_reason={plan.get('infeasible_reason')!r}" if plan.get("infeasible_reason") else ""))

out = []
for facts in ("on", "off"):
    data = json.loads(Path(f"benchmarks/results/planning_parallelism/pilot-facts-{facts}.json").read_text())
    for r in data["results"]:
        art = json.loads(Path(r["artifact"]).read_text())
        p, tr = r.get("planning") or {}, r["trace"]
        out.append(f"\n### {r['config']} · facts {facts} · {r['scenario']} → {r['status']}")
        calls = [c for c in art["llm_calls"] if c["phase"] == "planning"]
        errs = {a.get("attempt"): a for a in tr.get("validator_attempts") or []}
        for n, c in enumerate(calls, 1):
            lat = f"{c.get('latency_ms', 0)/1000:.1f}s"
            if c["outcome"] != "ok":
                out.append(f"- attempt {n}: {c['outcome']} (TIMEOUT)" if "Timeout" in c["outcome"] else f"- attempt {n}: {c['outcome']}")
                continue
            out.append(f"- attempt {n} ({lat}, {c['tokens'].get('output')} out tok): {plan_line(parse(c['raw']))}")
            a = errs.get(n)
            if a:
                out.append(f"  - {a.get('stage')}: " + " | ".join(a.get("errors") or [])[:700])
            else:
                out.append("  - validator: accepted" if r["status"] != "REJECTED" or n < len(calls) else "  - (no recorded error)")
        if not calls:
            out.append(f"- rule-based (M0): {tr.get('rule_rejection') or 'parsed'}")
        rows = art["task_rows"]
        claimed = [t for t in rows if t.get("robot")]
        out.append(f"- tasks stored {len(rows)}, claimed {len(claimed)}")
        if rows:
            by = {}
            for t in rows:
                by.setdefault(t["affinity_group"], set()).add(t.get("robot"))
            out.append("  - executed: " + "; ".join(f"{g}:{sorted(map(str, v))}" for g, v in by.items())
                       + " | " + ", ".join(f"{t['step_key'] or t['sequence_order']}={t['status']}" for t in rows))
        if r["status"] == "REJECTED":
            out.append(f"- rejection reason: {tr.get('rejection_reason') or tr.get('rule_rejection')}")
        for key in ("plan_first", "plan_accepted", "runtime", "rejection"):
            v = p.get(key)
            if v:
                out.append(f"- {key}: ok={v.get('ok')} first_failed={v.get('first_failed')} {json.dumps(v.get('notes') or {})[:300]}"
                           + (f" detection={v.get('detection')}" if key == "rejection" else ""))
        par = p.get("parallelism")
        if par:
            out.append(f"- three-way overlap {par.get('three_way_s')} s, robots {[t.get('robot') for t in par.get('three_way_tasks') or []]}, peak {par.get('peak_robots')}")
Path(sys.argv[1]).write_text("\n".join(out) + "\n")
print("\n".join(out))
