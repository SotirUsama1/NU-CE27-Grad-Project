"""Warehouse DAG planner benchmark suite."""

import os

os.environ.setdefault("PERSON_QUESTION_S", "0")  # nobody answers a benchmark's questions (Part E)
os.environ.setdefault(
    "ASK_UNCLEAR_MISSIONS", "0"
)  # nor about its text: an unclear mission is refused
