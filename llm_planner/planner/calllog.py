"""Append-only JSON-lines log. Step 3 writes one line per LLM attempt; step 4 adds status changes
and computes the metrics from these files."""
from __future__ import annotations

import json
import os
import time


class CallLog:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    def write(self, record: dict) -> None:
        record = {'ts': time.time(), **record}
        with open(self.path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')

    def read(self) -> list[dict]:
        if not os.path.isfile(self.path):
            return []
        return [json.loads(line) for line in open(self.path, encoding='utf-8') if line.strip()]
