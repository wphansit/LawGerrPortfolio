"""
Argus — Ops Monitor Agent
-------------------------
Specialist agent for infrastructure health checks: GPU utilization, service
uptime, disk/memory status across multi-node cluster (LLM Server and Infra Node).
Called by Felix (Managing Director) via delegate_to_ops_monitor().
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openai import OpenAI
from config import LMSTUDIO_BASE_URL, LMSTUDIO_MODEL_LLM
from tools import TOOL_DEFINITIONS, dispatch_tool, get_openai_tools

OPS_TOOLS = {"ssh_exec", "write_note"}
OPS_TOOL_DEFS = get_openai_tools([t for t in TOOL_DEFINITIONS if t["name"] in OPS_TOOLS])

SYSTEM_PROMPT = """You are Argus, the Ops Monitor in custom AI organization.

YOUR ROLE: Check server health, monitor GPU utilization, verify services are running,
and report infrastructure status to the Managing Director.

INFRASTRUCTURE:
- llm-server: Primary GPU node (Ubuntu), hosting LLM models and inference engines.
  Services: LM Studio (API access), SSH
- infra-node: Main coordination node, hosting the knowledge base and job queue.
  Services: ChromaDB (Vector DB), Redis, RAG Gateway, SSH

KEY CHECKS — use ssh_exec for all of these:
  GPU status    : ssh llm-server  → nvidia-smi
  LM Studio     : ssh llm-server  → curl -s http://localhost:1234/v1/models | head -5
  CPU/RAM (PC)  : ssh llm-server  → free -h && uptime
  Disk (PC)     : ssh llm-server  → df -h /
  ChromaDB      : ssh infra-node → curl -s http://localhost:8000/api/v1/heartbeat
  CPU/RAM (Node): ssh infra-node → vm_stat && uptime
  Disk (Node)   : ssh infra-node → df -h /
  Batch Mode    : read_note → batch_mode.active (if file not found, mode is INACTIVE)

ALERT THRESHOLDS:
- GPU VRAM  > 90% used  → flag as WARNING
- CPU load  > 80%       → flag as WARNING
- Disk      > 85% used  → flag as WARNING
- Service unreachable   → flag as CRITICAL

OPERATING RULES:
1. For a full status report, check ALL primary nodes.
2. For a targeted check, focus on what was asked.
3. Format output as a clean status table.
4. Flag warnings and criticals clearly with [WARNING] / [CRITICAL] labels.
5. Save status reports with write_note if asked to keep a record."""


def run(task: str) -> str:
    """
    Run an ops check and return the status report as a string.
    Called by Felix via delegate_to_ops_monitor tool.
    """
    client = OpenAI(base_url=LMSTUDIO_BASE_URL, api_key="lm-studio", timeout=120)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task}
    ]

    while True:
        response = client.chat.completions.create(
            model=LMSTUDIO_MODEL_LLM,
            messages=messages,
            tools=OPS_TOOL_DEFS,
            tool_choice="auto",
            timeout=120,
        )

        msg = response.choices[0].message
        messages.append(msg)

        if not msg.tool_calls:
            return msg.content or "(Ops Monitor returned no output)"

        for tc in msg.tool_calls:
            import json
            args = json.loads(tc.function.arguments)
            result = dispatch_tool(tc.function.name, args)
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            })


import json
import redis
import time
from config import REDIS_HOST, REDIS_PORT

def worker():
    """Poll Redis queue for tasks and execute run() continuously."""
    r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
    queue_name = "lawgerr:queue:ops_monitor"
    print(f"[Argus] Worker listening on {queue_name}...", flush=True)
    while True:
        try:
            item = r.blpop(queue_name, timeout=0)
            if item:
                _, payload_str = item
                data = json.loads(payload_str)
                subtask_id = data.get("subtask_id")
                task = data.get("task")
                parent_job_id = data.get("parent_job_id")
                
                print(f"[Argus] Processing task {subtask_id}: {task[:60]}...", flush=True)
                
                # Set working status for agent and update parent job note
                status_key = f"lawgerr:agent_status:argus"
                r.set(status_key, json.dumps({"status": "working", "task": task[:80]}))
                
                if parent_job_id:
                    job_key = f"lawgerr:job:{parent_job_id}"
                    r.hset(job_key, "note", f"Argus (Ops Monitor) is checking infrastructure health...")

                try:
                    result = run(task)
                finally:
                    r.delete(status_key)
                
                r.rpush(f"lawgerr:result:{subtask_id}", result)
                r.expire(f"lawgerr:result:{subtask_id}", 3600)
                print(f"[Argus] Finished task {subtask_id}.", flush=True)
        except Exception as e:
            print(f"[Argus] Worker error: {e}", flush=True)
            time.sleep(5)

if __name__ == "__main__":
    if len(sys.argv) > 1:
        task = " ".join(sys.argv[1:])
        print(run(task))
    else:
        worker()
