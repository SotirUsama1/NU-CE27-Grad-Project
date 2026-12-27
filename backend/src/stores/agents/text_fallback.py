"""The other place a mission's own text allows when the drive to its destination fails ("... to staging, and if the
way is blocked, to the centre of zone C"; hard-40 H26). A compact plan has no contingency rules, so
dag_recovery.validate_patch reads the text: the new place must be named after a word of condition or choice, in the
same sentence. Any other change of destination stays refused.
"""

from __future__ import annotations

import re

from helpers.asked import own_words
from stores.agents.interpretation.grounding import normalize_location_name

UNLOAD = "WAIT_FOR_UNLOAD"
CHOICE = re.compile(
    r"\b(?:if|or|otherwise|else|in case)\b|(?<!\w)(?:[وف]?(?:لو|إذا|اذا|أو|او)|و(?:إلا|الا))(?!\w)",
    re.IGNORECASE,
)
SENTENCE = re.compile(r"[.;!?؟؛\n]+(?:\s|$)")


def _names(node_id: str, node: dict) -> set[str]:
    names = {node_id, node.get("label") or "", *node.get("aliases", ())}
    if node.get("type") == "zone":
        names.add(f"zone {node['zone']}")
    return {normalize_location_name(name) for name in names} - {""}


def fallback_places(text: str, topo) -> set[str]:
    """The places named after a word of condition or choice, up to the end of its sentence."""
    said = []
    for sentence in SENTENCE.split(own_words(text)):
        if word := CHOICE.search(sentence):
            said.append(normalize_location_name(sentence[word.end() :]))
    return {
        node_id
        for node_id, node in topo.nodes.items()
        if node.get("label")
        and any(
            re.search(rf"(?<!\w){re.escape(n)}(?!\w)", s)
            for n in _names(node_id, node)
            for s in said
        )
    }


def text_rules(text: str, failed: dict, added: list[dict], topo) -> list[dict]:
    """Contingency rules of the text for the failed drive: its destination -> a place the text allows instead."""
    if failed["primitive_type"] != "NAVIGATE_TO":
        return []
    allowed = fallback_places(text, topo) - {failed["target_node"]}
    targets = {
        step["target_node"]
        for step in added
        if step["primitive_type"] == UNLOAD and step["affinity_group"] == failed["affinity_group"]
    }
    return [
        {"trigger_node": failed["target_node"], "fallback_node": node, "requires_inspection": False}
        for node in sorted(targets & allowed)
    ]
