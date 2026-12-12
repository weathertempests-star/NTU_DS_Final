"""Claude 呼叫核心：快取 → 可用性檢查 → 呼叫 → stop_reason 檢查 → 結構化輸出驗證 → 重試一次 → 寫快取。

設計重點（見 docs/contracts/part-d.md 與 reports/2026-12-10-part-d-direction-and-agent-plan.md §4）：
- 結構化輸出：`messages.create(..., output_config={"format": {"type": "json_schema", ...}, "effort": ...})`，
  回來的文字再用 pydantic 驗證一次。
- 不送 temperature／top_p、不送 thinking（Opus 5.5 預設 adaptive，深度只用 effort 控制）、不強制 tool_choice。
- 先看 `stop_reason`：`refusal`、`max_tokens` 都不讀內容，直接回錯誤（不寫快取）。
- 驗證不過（JSON 壞掉、引用了輸入以外的編號、類別不在 vocab）就把問題回饋給模型重試一次；
  第二次仍有問題時，用驗證器清理後的結果（把不合法的項目丟掉），清理後仍不可用才報錯。
- 沒有 key 或 DEMO_OFFLINE=1 時只讀快取；未命中丟 `LLMUnavailable`（API 層轉成 HTTP 503 llm_unavailable）。
- 每次實際呼叫都把 token 用量寫進 `llm_usage.jsonl`。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import anthropic
from pydantic import BaseModel, ValidationError

from app.backend import config
from app.backend.llm.cache import LLMCache, UsageLog, cache_key

# 逾時與重試要讓最壞等待有上限（demo 現場不能讓前端轉圈好幾分鐘）。實測最慢的 relations 約 12 秒。
# 一次 _create 最壞 = API_TIMEOUT_S × (1 + API_MAX_RETRIES) = 90 秒；驗證重試再一次時最壞約 180 秒。
API_TIMEOUT_S = 45.0         # 單次請求逾時（秒）
API_MAX_RETRIES = 1          # SDK 對 429/5xx/連線錯誤／逾時的自動重試次數


class LLMUnavailable(Exception):
    """沒有 key、離線模式、或 key 無效，且快取未命中。API 層回 503 llm_unavailable。"""


class LLMError(Exception):
    """呼叫成功送出但無法得到可用結果（拒答、截斷、上游錯誤、輸出驗證失敗）。"""

    def __init__(self, kind: str, status: int = 502):
        super().__init__(kind)
        self.kind = kind          # refused | truncated | rate_limited | connection | api_error | invalid_output
        self.status = status


@dataclass
class Task:
    """一次 LLM 任務的定義（由 tasks.py 組出來）。

    - cache_input：決定快取鍵的輸入（只放 row、參數、prompt 版本，不放 prompt 全文）。
    - system／user：prompt。
    - schema：送給 API 的 JSON schema；model：用來驗證回應的 pydantic 類別。
    - validate(parsed) -> (result, problems)：result 是清理後可回傳的 dict（不可用時為 None），
      problems 是給模型看的問題清單（空清單代表完全合格）。
    """
    endpoint: str
    cache_input: dict
    system: str
    user: str
    schema: dict
    model: type[BaseModel]
    validate: Callable[[BaseModel], tuple[dict | None, list[str]]]
    effort: str = "low"
    max_tokens: int = 4000


def _text_of(resp) -> str:
    """取回應中的文字區塊（略過 thinking 區塊）。"""
    parts = [getattr(b, "text", "") for b in (resp.content or []) if getattr(b, "type", None) == "text"]
    return "".join(parts)


class LLMService:
    """LLM 呼叫服務。`client` 可注入（測試用假 client）；不注入時依 config 建立官方 SDK client。"""

    def __init__(self, client=None, cache_dir: Path | str | None = None, model: str | None = None):
        cache_dir = Path(cache_dir) if cache_dir is not None else Path(config.DATA_CACHE_DIR)
        self.cache = LLMCache(cache_dir / "llm_cache.sqlite")
        self.usage = UsageLog(cache_dir / "llm_usage.jsonl")
        self.model = model or config.LLM_MODEL
        self._client = client
        self._client_lock = threading.Lock()
        self._key_locks: dict[str, threading.Lock] = {}
        self._key_locks_lock = threading.Lock()

    # ---- client 與可用性 ----
    def _get_client(self):
        """回傳可用的 client；沒有 key 時回 None。"""
        if self._client is not None:
            return self._client
        if not config.ANTHROPIC_API_KEY:
            return None
        with self._client_lock:
            if self._client is None:
                self._client = anthropic.Anthropic(
                    api_key=config.ANTHROPIC_API_KEY, timeout=API_TIMEOUT_S, max_retries=API_MAX_RETRIES)
        return self._client

    def available(self) -> bool:
        """是否能即時呼叫（非離線且有 client）。快取命中不受此限。"""
        return not config.DEMO_OFFLINE and (self._client is not None or bool(config.ANTHROPIC_API_KEY))

    def _lock_for(self, key: str) -> threading.Lock:
        """同一個快取鍵同時只允許一個請求實際呼叫 API，避免重複計費。"""
        with self._key_locks_lock:
            return self._key_locks.setdefault(key, threading.Lock())

    # ---- 主流程 ----
    def run(self, task: Task) -> tuple[dict, str]:
        """執行任務，回傳 (result, source)；source 為 "cache" 或 "live"。"""
        key = cache_key(task.endpoint, self.model, task.cache_input)
        hit = self.cache.get(key)
        if hit is not None:
            return hit, "cache"
        if config.DEMO_OFFLINE:
            raise LLMUnavailable("offline")
        client = self._get_client()
        if client is None:
            raise LLMUnavailable("no_key")

        with self._lock_for(key):
            hit = self.cache.get(key)          # 等鎖期間別人可能已經寫好
            if hit is not None:
                return hit, "cache"
            result = self._call_with_retry(client, task)
            self.cache.put(key, task.endpoint, self.model, task.cache_input, result)
            return result, "live"

    def _call_with_retry(self, client, task: Task) -> dict:
        messages: list[dict] = [{"role": "user", "content": task.user}]
        last_result: dict | None = None
        for attempt in (1, 2):
            try:
                resp = self._create(client, task, messages, attempt)
            except LLMError:
                if last_result is not None:    # 重試失敗（拒答、截斷、上游錯誤）時退回第一次清理後的結果
                    return last_result
                raise
            text = _text_of(resp)
            try:
                parsed = task.model.model_validate_json(text)
            except ValidationError as e:
                result, problems = None, [f"Output did not match the required JSON schema: {e.errors()[:3]}"]
            else:
                result, problems = task.validate(parsed)
            if result is not None:
                last_result = result
            if not problems:
                return result
            if attempt == 1:
                feedback = ("Your previous answer had these problems:\n- " + "\n- ".join(problems)
                            + "\nReturn the full corrected answer in the same JSON format.")
                messages = messages + [{"role": "assistant", "content": text or "{}"},
                                       {"role": "user", "content": feedback}]
        if last_result is not None:
            return last_result                 # 第二次仍不完美：用驗證器清理後的結果
        raise LLMError("invalid_output", 502)

    def _create(self, client, task: Task, messages: list[dict], attempt: int):
        """送出一次請求、記錄用量、檢查 stop_reason。上游錯誤轉成 LLMError／LLMUnavailable。"""
        t0 = time.perf_counter()
        try:
            resp = client.messages.create(
                model=self.model,
                max_tokens=task.max_tokens,
                system=task.system,
                messages=messages,
                output_config={"effort": task.effort,
                               "format": {"type": "json_schema", "schema": task.schema}},
            )
        except anthropic.RateLimitError:
            self._log(task, attempt, t0, None, error="rate_limited")
            raise LLMError("rate_limited", 503)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            self._log(task, attempt, t0, None, error="auth")
            raise LLMUnavailable("auth")
        except anthropic.APIStatusError as e:
            self._log(task, attempt, t0, None, error=f"status_{e.status_code}")
            raise LLMError("api_error", 502)
        except anthropic.APIConnectionError:
            self._log(task, attempt, t0, None, error="connection")
            raise LLMError("connection", 503)

        self._log(task, attempt, t0, resp)
        stop = getattr(resp, "stop_reason", None)
        if stop == "refusal":
            raise LLMError("refused", 502)
        if stop == "max_tokens":
            raise LLMError("truncated", 502)
        return resp

    def _log(self, task: Task, attempt: int, t0: float, resp, error: str | None = None) -> None:
        """寫一行用量紀錄（不含 prompt 與 key）。"""
        rec = {"endpoint": task.endpoint, "model": self.model, "attempt": attempt, "effort": task.effort,
               "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
        if resp is not None:
            u = getattr(resp, "usage", None)
            for f in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
                rec[f] = getattr(u, f, None) if u is not None else None
            rec["stop_reason"] = getattr(resp, "stop_reason", None)
            rid = getattr(resp, "_request_id", None)
            if isinstance(rid, str):
                rec["request_id"] = rid
        if error:
            rec["error"] = error
        try:
            self.usage.write(rec)
        except OSError:
            pass                               # 用量紀錄失敗不影響回應


_SERVICE: LLMService | None = None
_SERVICE_LOCK = threading.Lock()


def get_service() -> LLMService:
    """行程內單例（API 層用；測試以 dependency_overrides 換成注入假 client 的實例）。"""
    global _SERVICE
    if _SERVICE is None:
        with _SERVICE_LOCK:
            if _SERVICE is None:
                _SERVICE = LLMService()
    return _SERVICE
