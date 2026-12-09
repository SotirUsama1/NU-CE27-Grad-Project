"""Digest of the C5 iteration 2 easy-box pilot. Read-only. Run from backend: python3 <this> <out.md>."""
import json, sys
from datetime import datetime
from pathlib import Path
sys.path[:0] = ["src", "."]
from benchmarks.planning import Dag, LOAD, UNLOAD, NAV, INSPECT
from stores.agents.prompts import compact_candidate
from stores.agents.interpretation import extract_json

OUT = Path("benchmarks/results/planning_easy")

def parse(raw):
    try:
        return extract_json(raw)
    except Exception as exc:
        return {"_parse_error": str(exc)}

def shape(plan):
    """Groups, which steps wait (transitively) on the inspection, cross-group edges."""
    steps = plan.get("steps") if isinstance(plan, dict) else None
    if not steps:
        return f"no steps; infeasible_reason={plan.get('infeasible_reason')!r}" if isinstance(plan, dict) else "unreadable"
    dag = Dag(steps)
    if dag.error:
        return f"not a DAG: {dag.error}"
    insp = [s for s in dag.steps if s.get("primitive_type") == INSPECT]
    groups = {}
    for s in dag.steps:
        groups.setdefault(s.get("affinity_group"), []).append(s)
    parts = []
    for g, members in groups.items():
        boxes = sorted({dag.box_of(s) or "" for s in members if s.get("primitive_type") == LOAD} - {""})
        dest = sorted({s.get("target_node") for s in members if s.get("primitive_type") == UNLOAD})
        waits = [s["step_key"] for s in members if any(i["step_key"] in dag.anc[s["step_key"]] for i in insp)]
        kinds = "/".join(sorted({s.get("required_capability") or "?" for s in members}))
        parts.append(f"group {g} [{kinds}] boxes {boxes} -> {dest}; waits on inspection: {waits or 'none'}")
    return f"inspections at {[i.get('target_node') for i in insp]}; " + " | ".join(parts)

lines = []
for name in ("controls", "control-serialized", "m0", "m2"):
    path = OUT / f"{name}.json"
    if not path.exists():
        continue
    data = json.loads(path.read_text())
    for r in data["results"]:
        art = json.loads(Path(r["artifact"]).read_text())
        p, tr = r.get("planning") or {}, r["trace"]
        lines.append(f"\n## {r['config']} · {r['scenario']} → {r['status']}")
        calls = [c for c in art["llm_calls"] if c["phase"] == "planning"]
        hist = {a.get("attempt"): a for a in tr.get("validator_attempts") or []}
        for n, c in enumerate(calls, 1):
            if c["outcome"] != "ok":
                lines.append(f"- attempt {n}: **{c['outcome']}**" + (" (TIMEOUT)" if "Timeout" in c["outcome"] else ""))
                continue
            tok = c.get("tokens") or {}
            plan = parse(c.get("raw_full", c.get("raw", "")))
            lines.append(f"- attempt {n}: {c.get('latency_ms', 0)/1000:.1f} s, tokens in {tok.get('input')} / out {tok.get('output')}")
            lines.append(f"  - shape: {shape(plan)}")
            lines.append("  - candidate:\n```\n" + compact_candidate(plan) + "\n```")
            a = hist.get(n)
            lines.append(f"  - {a['stage']}: " + (" | ".join(dict.fromkeys(a.get('errors') or [])) or "(no errors)") if a else "  - validator: accepted")
        if not calls and tr.get("rule_rejection"):
            lines.append(f"- rule path rejected: {tr['rule_rejection']}")
        for key in ("plan_first", "plan_accepted", "runtime"):
            v = p.get(key)
            if v:
                lines.append(f"- **{key}**: ok={v.get('ok')} first_failed={v.get('first_failed')} notes={json.dumps(v.get('notes') or {})}")
        rt = p.get("runtime") or {}
        if rt.get("assignment"):
            lines.append(f"- assignment: {rt['assignment']}")
        if rt.get("sequence"):
            lines.append("- sequence evidence: ```" + json.dumps(rt["sequence"]) + "```")
        par = p.get("parallelism")
        if par is not None:
            if not par.get("measured"):
                lines.append("- three-way overlap: **not measured** (nothing ran)")
            else:
                lines.append(f"- three-way overlap {par['three_way_s']} s on {[(t['robot'], t['step_key']) for t in par['three_way_tasks']]}; peak robots {par['peak_robots']}; makespan {par['makespan_s']} s")
        rows = art["task_rows"]
        if rows:
            t0 = min(datetime.fromisoformat(t["claimed_at"]) for t in rows if t.get("claimed_at"))
            lines.append("- task windows (s from first claim):")
            for t in sorted(rows, key=lambda t: t.get("claimed_at") or ""):
                c0 = (datetime.fromisoformat(t["claimed_at"]) - t0).total_seconds() if t.get("claimed_at") else None
                c1 = (datetime.fromisoformat(t["completed_at"]) - t0).total_seconds() if t.get("completed_at") else None
                lines.append(f"  - {t['task_id']} {t['step_key'] or t['sequence_order']} {t['primitive_type']} {t['target_node']} group={t['affinity_group']} robot={t['robot']} {t['status']} [{c0}, {c1}] deps={t['depends_on']}")
        else:
            lines.append("- no task rows stored, no claims")
Path(sys.argv[1]).write_text("\n".join(lines) + "\n")
print("\n".join(lines))
