"""The places of the warehouse for prompt grounding, all or only those a mission mentions (split out of
TopoGraphStore.py)."""

from __future__ import annotations

import re
from collections import defaultdict

from stores.topo.base import TopoBase


class Locations(TopoBase):
    def location_summary(self, max_boxes_per_zone: int | None = None) -> dict:
        """Return a self-contained location index for LLM prompt grounding.

        Groups nodes by zone: ``boxes`` (storage locations), ``aisles``,
        ``junctions`` (Passing Junctions), and ``landmarks`` (docks, truck,
        home, racks, zone centers). No external ROS dependencies.

        Args:
            max_boxes_per_zone: If set, keep only the first N boxes per zone
                (sorted by label) to bound prompt size. ``None`` keeps all.
        """
        self.ensure_loaded()
        summary: dict[str, dict] = defaultdict(
            lambda: {"boxes": [], "aisles": [], "junctions": [], "landmarks": []}
        )

        landmark_types = {"dock", "home", "truck", "rack", "zone"}

        for node_id, node in self.nodes.items():
            zone = node.get("zone", "?")
            ntype = node.get("type", "?")
            entry = {"id": node_id, "x": node["x"], "y": node["y"]}
            if ntype == "box":
                entry["label"] = node.get("label", node_id)
                summary[zone]["boxes"].append(entry)
            elif ntype == "aisle":
                summary[zone]["aisles"].append(entry)
            elif ntype == "junction":
                summary[zone]["junctions"].append(entry)
            elif ntype in landmark_types:
                entry["label"] = node.get("label", node_id)
                entry["kind"] = ntype
                entry["aliases"] = node.get("aliases", [])  # C6 T015a: "delivery truck" is the dock
                summary[zone]["landmarks"].append(entry)

        # Sort boxes within each zone by label for stable output
        for zone_data in summary.values():
            zone_data["boxes"].sort(key=lambda b: b.get("label", b["id"]))
            if max_boxes_per_zone is not None:
                zone_data["boxes"] = zone_data["boxes"][:max_boxes_per_zone]

        return dict(summary)


_BOX_MENTION = re.compile(r"\b(?:box[\s_-]*)?([a-d])[\s_-]?(\d{1,3})\b", re.IGNORECASE)


def extract_relevant_location_summary(
    topo: Locations, text: str, max_boxes_per_zone: int = 6
) -> dict[str, dict]:
    """Keep every named landmark and junction, plus sampled and requested boxes."""
    requested = {
        f"box_{zone.lower()}_{int(number):03d}" for zone, number in _BOX_MENTION.findall(text)
    }
    summary = topo.location_summary()
    for zone in summary.values():
        zone["boxes"] = [
            box
            for position, box in enumerate(zone["boxes"])
            if position < max_boxes_per_zone or box["id"] in requested
        ]
    return summary
