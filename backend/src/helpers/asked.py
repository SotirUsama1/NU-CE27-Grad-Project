"""A mission whose text was not clear, after the person answered the planner's question (stores/agents/ask_unclear.py):
the question and the answer are two more lines of the mission's text, so every prompt that shows the text has them.

Code that looks for boxes, racks or an "or" in the text reads ``own_words``: "A-037 or A-042?" in the planner's
question is not the person's choice."""

from __future__ import annotations

ASKED, ANSWERED = "\nYou asked: ", "\nThey answered: "


def one_line(text: str) -> str:
    return " ".join(text.split())


def as_said(reply: str) -> str:
    """The planner's side of the chat keeps its lines (a list, a second paragraph), but never the two marks."""
    return reply.strip().replace(ASKED.strip(), "Question:").replace(ANSWERED.strip(), "Answer:")


def times_asked(text: str) -> int:
    return text.count(ASKED)


def first_text(text: str) -> str:
    """The mission as it was sent."""
    return text.split(ASKED)[0]


def own_words(text: str) -> str:
    """The mission as it was sent and the person's answers, one sentence each, without the questions."""
    first, *talk = text.split(ASKED)
    return "\n ".join([first, *(turn.partition(ANSWERED)[2] for turn in talk)])


def turns(text: str) -> list[dict[str, str]]:
    """The talk so far, the mission as the person's first turn."""
    first, *talk = text.split(ASKED)
    said = [{"who": "person", "text": first}]
    for turn in talk:
        question, _, answer = turn.partition(ANSWERED)
        said += [{"who": "llm", "text": question}, {"who": "person", "text": answer}]
    return said
