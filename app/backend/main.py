"""FastAPI 入口。自動掛上 app/backend/api/ 內每個定義了 `router` 的模組。

啟動：.venv/bin/uvicorn app.backend.main:app --port 8000
"""
import importlib
import pkgutil

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.backend import api as api_pkg

app = FastAPI(title="Research Timeline Explorer")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

for mod in pkgutil.iter_modules(api_pkg.__path__):
    module = importlib.import_module(f"{api_pkg.__name__}.{mod.name}")
    if hasattr(module, "router"):
        app.include_router(module.router, prefix="/api")
