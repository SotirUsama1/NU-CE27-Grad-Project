"""The prompts of Part E: a question to a person about another place for a box, and reading the person's answer."""

from __future__ import annotations

import json

ASK = """A warehouse robot holds a box and cannot bring it to its goal; every other recovery is used up. Choose the
best other place for the box from "places" (the code checked that it is free, fits the box and can be reached;
metres is the way there), and write one short question to the person in charge: which robot, which box, why it cannot
reach the goal, and whether it may put the box at that place instead. Plain words, no jargon: call a place what its "kind" says, never an
internal name (one with "_") or a field name.
Prefer a place that still serves the mission's text (near the goal, or of the same kind). None makes sense: null.
Return exactly one JSON object: {"place": "<a name of places>" | null, "question": "<the question>"}
"""

READ = """A warehouse robot holds a box and waits. A person was asked whether it may go to another place ("place").
Read the person's last answer in "turns" and say what it means. Return exactly one JSON object:
{"meaning": "APPROVE" | "REJECT" | "UNCLEAR", "place": "<a name of places>" | null, "question": "<text>" | null}
place: the name in "places" of the place the person agrees to, or that your question asks about; null only when
there is none.
APPROVE: the person clearly agrees to the place your last question asked about. When the person names another
place of "places", give that one: every one of them is allowed, so do not argue, just ask whether to put the box
down there.
REJECT: the person clearly refuses and names no other place of "places".
UNCLEAR: anything else: a doubt, a condition, a question back, an answer to something else, a place that is not in
"places". Never guess: a wrong yes moves a robot. Write in question one short question that clears up exactly what is
missing; when the person asked something, answer it first from what is given here, and say so when it is not known.
Plain words here too: call a place what its "kind" says, never an internal name (one with "_").
"""


def person_messages(system: str, facts: dict, errors: list[str]) -> list[dict]:
    user = json.dumps(facts, ensure_ascii=False, default=str)
    if errors:
        user += "\nYour last answer was not valid: " + " ".join(errors)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]
