"""The landmark index the planner may pick places from."""

from __future__ import annotations


def render_location_summary(summary: dict[str, dict]) -> str:
    """Human-readable landmark index from ``TopoGraph.location_summary()``.

    Boxes and landmarks render as ``label (id)``; junctions as bare ids.
    Unlabeled aisles are skipped - they are internal corridors, not places
    a mission would name.
    """
    sections: list[str] = []
    for zone in sorted(summary):
        data = summary[zone]
        lines = [f"Zone {zone}:"]
        for box in data.get("boxes") or []:
            lines.append(f"  - {box['label']} (id: {box['id']})")
        for landmark in data.get("landmarks") or []:
            also = "".join(f", also called {name}" for name in landmark.get("aliases") or ())
            kind = landmark.get("kind", "landmark")
            lines.append(f"  - {landmark['label']}{also} ({kind}; id: {landmark['id']})")
        for junction in data.get("junctions") or []:
            lines.append(f"  - junction {junction['id']}")
        if len(lines) == 1:
            lines.append("  - (no named locations)")
        sections.append("\n".join(lines))
    return "\n".join(sections)
