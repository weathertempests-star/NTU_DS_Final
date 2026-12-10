"""LLM 服務（WP6）：Claude 呼叫、SQLite 快取、L1–L4 任務。

- `service.py`：呼叫核心（快取、可用性、stop_reason、驗證與重試、用量紀錄）。
- `cache.py`：`llm_cache.sqlite` 與 `llm_usage.jsonl`。
- `tasks.py`：relations（L2）、shift（L3）、parse-query（L1）、related-work（L4）的 prompt 與驗證。
"""
