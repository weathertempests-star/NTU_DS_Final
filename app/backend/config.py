"""集中設定：路徑與環境變數。所有模組都從這裡讀，不要自己讀 os.environ。"""
import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")


def _path(name: str, default: str) -> Path:
    p = Path(os.environ.get(name, default))
    return p if p.is_absolute() else REPO_ROOT / p


ARXIV_DATA_DIR = _path("ARXIV_DATA_DIR", "Dataset/arxiv")        # vectors.npy, payloads.jsonl
DATA_CACHE_DIR = _path("DATA_CACHE_DIR", "app/data_cache")       # prepare_data.py 的輸出、SQLite
USER_DATA_DIR = _path("USER_DATA_DIR", "app/user_data")          # 帳號與收藏（accounts.sqlite）；不是快取，刪掉就沒了
DEMO_OFFLINE = os.environ.get("DEMO_OFFLINE", "0") == "1"        # 1 = OpenAlex/LLM 只讀快取
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY") or None
OPENALEX_API_KEY = os.environ.get("OPENALEX_API_KEY") or None
OPENALEX_MAILTO = os.environ.get("OPENALEX_MAILTO") or None
LLM_MODEL = os.environ.get("LLM_MODEL", "claude-opus-5-5")
