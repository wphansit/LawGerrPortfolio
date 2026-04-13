"""
LawGerr Internal Ops Monitor
-----------------------------
Internal-only FastAPI dashboard for monitoring:
  - Agent statuses (Felix, Argus, Iris, Lex, Hana, Echo, Axel, VERA)
  - Case queue depths and job statuses from Redis
  - Infrastructure health (LLM Server, RAG Server, ChromaDB, Redis)

Run:
  python monitor.py
  → http://0.0.0.0:7861
"""

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import redis as redis_lib
import requests
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import (
    LMSTUDIO_BASE_URL,
    LMSTUDIO_MINI_URL,
    RAG_SERVER_URL,
    CHROMADB_HOST,
    CHROMADB_PORT,
    REDIS_HOST,
    REDIS_PORT,
)

# -- App Setup -----------------------------------------------------------------
app = FastAPI(title="LawGerr Internal Ops Monitor", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# -- Known agents and their Redis status keys ----------------------------------
AGENTS = {
    "felix":  {"name": "Felix",  "role": "Managing Director",   "key": "lawgerr:agent_status:felix"},
    "argus":  {"name": "Argus",  "role": "Ops Monitor",         "key": "lawgerr:agent_status:argus"},
    "iris":   {"name": "Iris",   "role": "Researcher",          "key": "lawgerr:agent_status:iris"},
    "lex":    {"name": "Lex",    "role": "Senior Legal Counsel","key": "lawgerr:agent_status:lex"},
    "hana":   {"name": "Hana",   "role": "Senior HR / QA",      "key": "lawgerr:agent_status:hana"},
    "axel":   {"name": "Axel",   "role": "Engineer",            "key": "lawgerr:agent_status:axel"},
    "vera":   {"name": "VERA",   "role": "Junior HR",           "key": "lawgerr:agent_status:vera"},
    "echo":   {"name": "Echo",   "role": "Customer Support",    "key": "lawgerr:agent_status:echo"},
}

# -- Queues to monitor ---------------------------------------------------------
QUEUES = {
    "intake":      "lawgerr:queue:intake",
    "ops_monitor": "lawgerr:queue:ops_monitor",
    "lex_legal":   "lawgerr:queue:lex_legal",
    "researcher":  "lawgerr:queue:researcher",
    "engineer":    "lawgerr:queue:engineer",
    "hr":          "lawgerr:queue:hr",
}

# -- Helpers -------------------------------------------------------------------
def _redis() -> redis_lib.Redis:
    return redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)


def _http_ok(url: str, timeout: float = 3.0) -> bool:
    try:
        r = requests.get(url, timeout=timeout)
        return r.status_code < 500
    except Exception:
        return False


def _http_json(url: str, timeout: float = 3.0) -> Optional[Any]:
    try:
        r = requests.get(url, timeout=timeout)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


# -- API: Service Health -------------------------------------------------------
@app.get("/api/monitor/health")
def health():
    services: Dict[str, Any] = {}

    # Redis
    try:
        r = _redis()
        r.ping()
        services["redis"] = {"ok": True, "label": f"{REDIS_HOST}:{REDIS_PORT}"}
    except Exception as e:
        services["redis"] = {"ok": False, "label": str(e)[:80]}

    # LLM Server
    lms_data = _http_json(f"{LMSTUDIO_BASE_URL}/models")
    if lms_data:
        model_ids = [m.get("id", "?") for m in lms_data.get("data", [])]
        services["lmstudio"] = {"ok": True, "label": f"{len(model_ids)} model(s)", "models": model_ids}
    else:
        services["lmstudio"] = {"ok": False, "label": "Unreachable"}

    # RAG Server
    rag_ok = _http_ok(f"{RAG_SERVER_URL}/health")
    services["rag"] = {"ok": rag_ok, "label": RAG_SERVER_URL if rag_ok else "Unreachable"}

    # ChromaDB
    chroma_data = _http_json(f"http://{CHROMADB_HOST}:{CHROMADB_PORT}/api/v1/heartbeat")
    if chroma_data:
        services["chromadb"] = {"ok": True, "label": f"{CHROMADB_HOST}:{CHROMADB_PORT}"}
    else:
        services["chromadb"] = {"ok": False, "label": "Unreachable"}

    return {"services": services, "checked_at": datetime.now().isoformat()}


# -- API: Agent Statuses -------------------------------------------------------
@app.get("/api/monitor/agents")
def agents():
    try:
        r = _redis()
    except Exception:
        return {"agents": {}, "error": "Redis unavailable"}

    result = {}
    for agent_id, meta in AGENTS.items():
        raw = r.get(meta["key"])
        if raw:
            try:
                data = json.loads(raw)
                status = data.get("status", "unknown")
                task = data.get("task", "")
            except Exception:
                status, task = "unknown", ""
        else:
            status, task = "idle", ""
        result[agent_id] = {
            "name": meta["name"],
            "role": meta["role"],
            "status": status,
            "task": task,
        }
    return {"agents": result, "checked_at": datetime.now().isoformat()}


# -- API: Queue Depths ---------------------------------------------------------
@app.get("/api/monitor/queues")
def queues():
    try:
        r = _redis()
    except Exception:
        return {"queues": {}, "error": "Redis unavailable"}

    result = {}
    for name, key in QUEUES.items():
        try:
            result[name] = {"key": key, "depth": r.llen(key)}
        except Exception:
            result[name] = {"key": key, "depth": -1}
    return {"queues": result, "checked_at": datetime.now().isoformat()}


# -- API: Recent Cases ---------------------------------------------------------
@app.get("/api/monitor/cases")
def cases(limit: int = 30):
    try:
        r = _redis()
    except Exception:
        return {"cases": [], "error": "Redis unavailable"}

    job_keys = list(r.scan_iter("lawgerr:job:*", count=200))

    jobs = []
    for key in job_keys:
        try:
            data = r.hgetall(key)
            if data:
                jobs.append({
                    "case_id":      data.get("case_id", key.split(":")[-1]),
                    "status":       data.get("status", "unknown"),
                    "note":         data.get("note", ""),
                    "question":     data.get("question", "")[:120],
                    "submitted_at": data.get("submitted_at", data.get("started_at", "")),
                    "updated_at":   data.get("updated_at", ""),
                    "source_url":   data.get("source_url", ""),
                })
        except Exception:
            pass

    # Sort newest first by submitted_at
    jobs.sort(key=lambda j: j.get("submitted_at") or "", reverse=True)

    # Count by status
    status_counts: Dict[str, int] = {}
    for j in jobs:
        s = j["status"]
        status_counts[s] = status_counts.get(s, 0) + 1

    return {
        "cases": jobs[:limit],
        "total": len(jobs),
        "by_status": status_counts,
        "checked_at": datetime.now().isoformat(),
    }


# -- API: Full Overview (single call for dashboard) ----------------------------
@app.get("/api/monitor/overview")
def overview():
    return {
        "health":  health(),
        "agents":  agents(),
        "queues":  queues(),
        "cases":   cases(limit=20),
        "server_time": datetime.now().isoformat(),
    }


# -- Serve Dashboard HTML ------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def root():
    html_path = STATIC_DIR / "monitor.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


# -- Entry Point ---------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    print("LawGerr Internal Ops Monitor — starting on http://0.0.0.0:7861")
    uvicorn.run("monitor:app", host="0.0.0.0", port=7861, reload=False)
