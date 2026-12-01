"""Thin client for OpenAI-compatible chat endpoints (Gemini, Groq). Standard library only.

One call = one POST to <base_url>chat/completions. The client:
  - sends temperature 0 and, if enabled, JSON mode (response_format json_object)
  - waits and tries again on rate limits (HTTP 429) and server errors (5xx), using retry-after;
    this waiting time is counted separately so latency metrics can leave it out
  - returns the text plus token counts (prompt, completion, cached) and the time of the call

No LangChain, no openai package: the request is a plain JSON POST, so tests can replace send().
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

CONFIG_DIR = os.path.join(os.path.dirname(__file__), '..', 'config')
ENV_FILE = os.path.join(os.path.dirname(__file__), '..', '.env')


class LLMError(RuntimeError):
    """The call failed for a reason a retry will not fix (bad key, unknown model, out of waits...)."""

    def __init__(self, message: str, waited: float = 0.0):
        super().__init__(message)
        self.waited = waited    # seconds spent waiting on 429/5xx before giving up


# Our own client name. Python's default "Python-urllib/3.x" is blocked by Groq's Cloudflare firewall
# (HTTP 403, "error code: 1010"), so every request names itself.
USER_AGENT = 'nu-ce27-llm-planner/0.3 (python urllib)'

# Waits when the provider gives no retry-after (e.g. Gemini 503 "high demand"): 5, 15, 30, 60 s.
BACKOFF_S = [5.0, 15.0, 30.0, 60.0]


@dataclass
class LLMReply:
    text: str
    model: str
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    cached_tokens: Optional[int] = None
    reasoning_tokens: Optional[int] = None   # "thinking" tokens, if the provider reports them
    latency_s: float = 0.0            # time of the successful HTTP call only
    rate_limit_wait_s: float = 0.0    # time spent waiting after 429 / 5xx
    http_attempts: int = 1
    finish_reason: Optional[str] = None
    usage: dict = field(default_factory=dict)


def load_env(path: str | None = None) -> None:
    """Read KEY=value lines from .env into os.environ (values already set in the shell win).
    The default path is looked up at call time, so tests can point ENV_FILE elsewhere."""
    path = path or ENV_FILE
    if not os.path.isfile(path):
        return
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_llm_config(path: str | None = None) -> dict:
    return json.load(open(path or os.path.join(CONFIG_DIR, 'llm.json')))


class LLMClient:
    def __init__(self, provider: str | None = None, model: str | None = None, config: dict | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.cfg = config or load_llm_config()
        self.provider = provider or self.cfg['default_provider']
        if self.provider not in self.cfg['providers']:
            raise LLMError(f'unknown provider {self.provider!r}; known: {sorted(self.cfg["providers"])}')
        self.p = self.cfg['providers'][self.provider]
        self.model = model or self.p['model']
        self.sleep = sleep
        self._api_key: Optional[str] = None

    @property
    def api_key(self) -> str:
        if self._api_key is None:
            load_env()
            key = os.environ.get(self.p['api_key_env'], '').strip()
            if not key:
                raise LLMError(f'no API key: set {self.p["api_key_env"]} in llm_planner/.env')
            self._api_key = key
        return self._api_key

    def body(self, messages: list[dict]) -> dict:
        body: dict[str, Any] = {'model': self.model, 'messages': messages,
                                'temperature': self.cfg['temperature'], 'max_tokens': self.cfg['max_tokens']}
        if self.p.get('json_mode'):
            body['response_format'] = {'type': 'json_object'}
        if self.p.get('reasoning_effort'):
            body['reasoning_effort'] = self.p['reasoning_effort']
        return body

    def send(self, body: dict) -> tuple[int, dict, dict]:
        """One HTTP POST. Returns (status, headers, json). Replaced by a fake in tests."""
        req = urllib.request.Request(
            self.p['base_url'].rstrip('/') + '/chat/completions',
            data=json.dumps(body).encode('utf-8'), method='POST',
            headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {self.api_key}',
                     'User-Agent': USER_AGENT, 'Accept': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=self.cfg['timeout_s']) as r:
                return r.status, dict(r.headers), json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            raw = e.read().decode('utf-8', 'replace')
            try:
                data = json.loads(raw)
            except ValueError:
                data = {'error': {'message': raw[:500]}}
            return e.code, dict(e.headers or {}), data
        except (urllib.error.URLError, TimeoutError) as e:
            return 0, {}, {'error': {'message': f'network error: {e}'}}

    def chat(self, messages: list[dict]) -> LLMReply:
        body = self.body(messages)
        waited, attempts = 0.0, 0
        while True:
            attempts += 1
            t0 = time.monotonic()
            status, headers, data = self.send(body)
            latency = time.monotonic() - t0
            if status == 200:
                return self._reply(data, latency, waited, attempts)
            msg = (data.get('error') or {}).get('message', '') if isinstance(data, dict) else str(data)
            if status in (429, 500, 502, 503, 504, 0) and attempts <= self.cfg['max_rate_limit_waits']:
                wait = _retry_after(headers, default=BACKOFF_S[min(attempts, len(BACKOFF_S)) - 1])
                wait = min(wait, self.cfg['max_wait_s'])
                self.sleep(wait)
                waited += wait
                continue
            if status == 403 and '1010' in msg:
                raise LLMError(f'{self.provider}: request blocked by the provider\'s firewall (Cloudflare 1010, '
                               f'not a key problem): {msg}', waited)
            if status in (401, 403):
                raise LLMError(f'{self.provider}: API key rejected (HTTP {status}): {msg}', waited)
            if status == 404:
                raise LLMError(f'{self.provider}: model {self.model!r} not found (HTTP 404): {msg}', waited)
            raise LLMError(f'{self.provider}: HTTP {status} after {attempts} tries '
                           f'({waited:.0f} s of waiting): {msg}', waited)

    def list_models(self) -> list[str]:
        """Model IDs this key can use (GET <base_url>models, OpenAI-compatible)."""
        req = urllib.request.Request(
            self.p['base_url'].rstrip('/') + '/models', method='GET',
            headers={'Authorization': f'Bearer {self.api_key}', 'User-Agent': USER_AGENT, 'Accept': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=self.cfg['timeout_s']) as r:
                data = json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            raise LLMError(f'{self.provider}: listing models failed (HTTP {e.code}): '
                           f'{e.read().decode("utf-8", "replace")[:300]}')
        return sorted(m.get('id', '') for m in data.get('data', []))

    def _reply(self, data: dict, latency: float, waited: float, attempts: int) -> LLMReply:
        try:
            choice = data['choices'][0]
            text = choice['message'].get('content') or ''
        except (KeyError, IndexError, TypeError):
            raise LLMError(f'{self.provider}: unexpected response: {json.dumps(data)[:300]}', waited)
        usage = data.get('usage') or {}
        details = usage.get('prompt_tokens_details') or {}
        out_details = usage.get('completion_tokens_details') or {}
        return LLMReply(text=text, model=data.get('model', self.model),
                        prompt_tokens=usage.get('prompt_tokens'), completion_tokens=usage.get('completion_tokens'),
                        cached_tokens=details.get('cached_tokens'),
                        reasoning_tokens=out_details.get('reasoning_tokens'), latency_s=latency, rate_limit_wait_s=waited,
                        http_attempts=attempts, finish_reason=choice.get('finish_reason'), usage=usage)


def _retry_after(headers: dict, default: float) -> float:
    lower = {k.lower(): v for k, v in headers.items()}
    for key in ('retry-after', 'x-ratelimit-reset-tokens', 'x-ratelimit-reset-requests'):
        value = lower.get(key)
        if value:
            seconds = _parse_seconds(str(value))
            if seconds is not None:
                return seconds + 0.5
    return default


def _parse_seconds(text: str) -> Optional[float]:
    """'2', '7.66s', '2m59.56s', '120ms' -> seconds."""
    text = text.strip()
    try:
        return float(text)
    except ValueError:
        pass
    total, num = 0.0, ''
    i = 0
    while i < len(text):
        ch = text[i]
        if ch.isdigit() or ch == '.':
            num += ch
        elif text[i:i + 2] == 'ms':
            total += float(num or 0) / 1000
            num, i = '', i + 1
        elif ch in 'hms':
            total += float(num or 0) * {'h': 3600, 'm': 60, 's': 1}[ch]
            num = ''
        else:
            return None
        i += 1
    return total if not num else None
