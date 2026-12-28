"""Read-only HTTP client for resident llama-server with telemetry tracking."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import statistics
import time
from typing import Any
import urllib.error
import urllib.request

from .config import DEFAULT_PMI_TIMEOUT_SEC, DEFAULT_SERVER_URL, DEFAULT_TIMEOUT_SEC


@dataclass
class ClientTelemetry:
    pmi_calls: int = 0
    pmi_cache_hits: int = 0
    chat_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    pmi_latencies: list[float] = field(default_factory=list)
    chat_latencies: list[float] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def summary(self, total_wall_sec: float | None = None) -> dict[str, Any]:
        pmi_mean = statistics.mean(self.pmi_latencies) if self.pmi_latencies else 0.0
        pmi_p95 = _percentile(self.pmi_latencies, 0.95) if self.pmi_latencies else 0.0
        chat_mean = statistics.mean(self.chat_latencies) if self.chat_latencies else 0.0
        out: dict[str, Any] = {
            "pmi_calls": self.pmi_calls,
            "pmi_cache_hits": self.pmi_cache_hits,
            "chat_calls": self.chat_calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cached_tokens": self.cached_tokens,
            "pmi_latency_mean_sec": round(pmi_mean, 4),
            "pmi_latency_p95_sec": round(pmi_p95, 4),
            "chat_latency_mean_sec": round(chat_mean, 3),
            "error_count": len(self.errors),
        }
        if total_wall_sec is not None:
            out["total_wall_sec"] = round(total_wall_sec, 2)
        return out


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, math.ceil(q * len(s)) - 1))
    return s[idx]


class LlamaServerClient:
    """Thin HTTP client for resident llama-server (/health, /v1/models, /completion, /v1/chat/completions)."""

    def __init__(
        self,
        base_url: str = DEFAULT_SERVER_URL,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
        pmi_timeout_sec: float = DEFAULT_PMI_TIMEOUT_SEC,
        max_retries: int = 2,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self.pmi_timeout_sec = pmi_timeout_sec
        self.max_retries = max_retries
        self.telemetry = ClientTelemetry()

    def _request_json(
        self,
        path: str,
        payload: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> tuple[dict[str, Any], float]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        eff_timeout = timeout or self.timeout_sec

        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, data=data, headers=headers)
            t0 = time.perf_counter()
            try:
                with urllib.request.urlopen(req, timeout=eff_timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    dt = time.perf_counter() - t0
                    return json.loads(raw), dt
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
                last_err = exc
                self.telemetry.errors.append(f"{path} attempt {attempt + 1}: {exc}")
                if attempt < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"llama-server API失敗 ({url}): {last_err}") from last_err

    def health(self) -> dict[str, Any]:
        res, _ = self._request_json("/health", payload=None, timeout=10.0)
        return res

    def model_name(self) -> str:
        try:
            res, _ = self._request_json("/v1/models", payload=None, timeout=10.0)
            models = res.get("models") or res.get("data") or []
            if models:
                first = models[0]
                return str(first.get("name") or first.get("id") or first.get("model") or "unknown")
        except Exception:
            pass
        return "unknown"

    def completion_logprobs(
        self,
        prompt: str,
        n_probs: int = 50,
        cache_prompt: bool = True,
    ) -> tuple[list[dict[str, Any]], float]:
        """Call /completion with n_predict=1, temperature=0, returning top_logprobs for token 0."""
        payload = {
            "prompt": prompt,
            "n_predict": 1,
            "n_probs": n_probs,
            "temperature": 0.0,
            "cache_prompt": cache_prompt,
        }
        res, dt = self._request_json("/completion", payload=payload, timeout=self.pmi_timeout_sec)
        self.telemetry.pmi_calls += 1
        self.telemetry.pmi_latencies.append(dt)

        timings = res.get("timings") or {}
        if isinstance(timings, dict):
            self.telemetry.prompt_tokens += int(timings.get("prompt_n") or 0)
            self.telemetry.completion_tokens += int(timings.get("predicted_n") or 0)
            self.telemetry.cached_tokens += int(timings.get("cache_n") or 0)

        probs = res.get("completion_probabilities") or []
        if not probs:
            raise RuntimeError(f"/completion が completion_probabilities を返しませんでした: keys={list(res.keys())}")
        top = probs[0].get("top_logprobs") or probs[0].get("probs") or []
        return top, dt

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.6,
        max_tokens: int = 2400,
        seed: int | None = None,
        reasoning_effort: str = "low",
    ) -> str:
        """Call /v1/chat/completions and return assistant message content."""
        payload: dict[str, Any] = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "reasoning_effort": reasoning_effort,
        }
        if seed is not None:
            payload["seed"] = seed

        res, dt = self._request_json("/v1/chat/completions", payload=payload, timeout=self.timeout_sec)
        self.telemetry.chat_calls += 1
        self.telemetry.chat_latencies.append(dt)

        usage = res.get("usage") or {}
        if isinstance(usage, dict):
            self.telemetry.prompt_tokens += int(usage.get("prompt_tokens") or 0)
            self.telemetry.completion_tokens += int(usage.get("completion_tokens") or 0)
            details = usage.get("prompt_tokens_details") or {}
            if isinstance(details, dict):
                self.telemetry.cached_tokens += int(details.get("cached_tokens") or 0)

        choices = res.get("choices") or []
        if not choices:
            raise RuntimeError(f"/v1/chat/completions の choices が空です: {res}")
        msg = choices[0].get("message") or {}
        content = msg.get("content")
        if content is None:
            content = ""
        return str(content).strip()
