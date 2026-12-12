"""Grounding: location names -> topological node ids."""

from __future__ import annotations

import re
from typing import Any


def normalize_location_name(name: Any) -> str:
    """Canonical form of a location mention (lowercased, no leading 'the')."""
    normalized = re.sub(r"[\s_-]+", " ", str(name or "").casefold()).strip()
    return normalized.removeprefix("the ")


def build_grounding_index(
    summary: dict[str, dict],
    *,
    include_ids: bool = True,
) -> dict[str, tuple[str, str]]:
    """normalized location -> (node_id, kind); the first label wins ties."""
    index: dict[str, tuple[str, str]] = {}
    canonical_ids: dict[str, tuple[str, str]] = {}
    for zone_data in summary.values():
        entries: list[tuple[str, str, str]] = []
        for box in zone_data.get("boxes") or []:
            entries.append((box["label"], box["id"], "box"))
        for landmark in zone_data.get("landmarks") or []:
            kind = landmark.get("kind", "landmark")
            for name in (landmark["label"], *landmark.get("aliases", ())):
                entries.append((name, landmark["id"], kind))
        for junction in zone_data.get("junctions") or []:
            entries.append((junction["id"], junction["id"], "junction"))
        for label, node_id, kind in entries:
            index.setdefault(normalize_location_name(label), (node_id, kind))
            if include_ids:
                canonical_ids.setdefault(normalize_location_name(node_id), (node_id, kind))
    return index | canonical_ids


def ground_location(
    index: dict[str, tuple[str, str]],
    name: str | None,
    *,
    labels: dict[str, tuple[str, str]] | None = None,
    exact: bool = False,
) -> tuple[str, str] | None:
    """Resolve a location mention to ``(node_id, kind)``, or ``None``.

    Exact (normalized) match first, then containment - preferring the
    shortest matching label, so "rack A2" resolves to ``rack_a2_0`` (the
    first sorted bay) rather than something accidental.
    """
    if not name:
        return None
    key = normalize_location_name(name)
    if not key:
        return None
    hit = index.get(key)
    if hit or exact:
        return hit
    candidates = [
        (known, resolved)
        for known, resolved in (index if labels is None else labels).items()
        if known and (key in known or known in key)
    ]
    if candidates:
        return min(candidates, key=lambda kv: len(kv[0]))[1]
    return None
