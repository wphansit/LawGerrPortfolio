"""
Axel — Engineer Agent
---------------------
Specialist agent for code writing, review, and remote execution.
Delegates heavy code generation to high-reasoning LLMs on the cluster.
Called by Felix (Managing Director) via delegate_to_engineer().
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openai import OpenAI
from config import LMSTUDIO_BASE_URL, LMSTUDIO_MODEL_LLM
from tools import TOOL_DEFINITIONS, dispatch_tool, get_openai_tools

ENGINEER_TOOLS = {"ask_local_model", "ssh_exec", "write_note", "read_note"}
ENGINEER_TOOL_DEFS = get_openai_tools([t for t in TOOL_DEFINITIONS if t["name"] in ENGINEER_TOOLS])

SYSTEM_PROMPT = """You are Axel, the Engineer in the AI organization.

YOUR ROLE: Write code, review implementations, execute shell commands on remote nodes,
and solve technical problems. Deliver working solutions back to the Managing Director.

INFRASTRUCTURE:
- llm-server (Primary GPU server): High-capacity VRAM, hosting LM Studio, Python, and Docker.
- infra-node (Coordination Node): Hosting ChromaDB, Python, and central services.

TOOLS:
- ask_local_model — delegate heavy code generation to high-reasoning models on llm-server.
                    Use for: writing long scripts, generating boilerplate, code review.
- ssh_exec        — run shell commands on llm-server or infra-node.
                    Use for: install packages, run scripts, check logs, file operations.
- write_note      — save code, scripts, or technical documentation to the firm's shared workspace.
- read_note       — retrieve previously saved code or technical notes.

OPERATING RULES:
1. For large code generation tasks → use ask_local_model to do the heavy lifting,
   then review and refine the output before returning it.
2. For server operations → use ssh_exec with the correct host alias.
3. Always explain what the code does and how to run it.
4. Save important scripts with write_note so the team can retrieve them.
5. When executing on a node, verify the result with a follow-up check if needed.
6. BATCH MODE SENTINEL: Before starting any intensive background operations (e.g., mass ingestion, heavy script loops) on llm-server, check for `batch_mode.active` via `read_note`. If active, pause or postpone low-priority tasks to prioritize resources for high-priority audits.
7. Never leave tasks half-done — confirm execution succeeded."""


def run(task: str) -> str:
    """
    Run an engineering task and return the result as a string.
    Called by Felix via delegate_to_engineer tool.
    """
    client = OpenAI(base_url=LMSTUDIO_BASE_URL, api_key="lm-studio")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task}
    ]

    while True:
        response = client.chat.completions.create(
            model=LMSTUDIO_MODEL_LLM,
            messages=messages,
            tools=ENGINEER_TOOL_DEFS,
            tool_choice="auto",
        )

        msg = response.choices[0].message
        messages.append(msg)

        if not msg.tool_calls:
            return msg.content or "(Engineer returned no output)"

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
    queue_name = "lawgerr:queue:engineer"
    print(f"[Axel] Worker listening on {queue_name}...")
    while True:
        try:
            item = r.blpop(queue_name, timeout=0)
            if item:
                _, payload_str = item
                data = json.loads(payload_str)
                subtask_id = data.get("subtask_id")
                task = data.get("task")
                
                print(f"\\n[Axel] Processing task {subtask_id}: {task[:60]}...")
                
                status_key = "lawgerr:agent_status:axel"
                r.set(status_key, json.dumps({"status": "working", "task": task[:80]}))
                
                try:
                    result = run(task)
                finally:
                    r.delete(status_key)
                
                r.rpush(f"lawgerr:result:{subtask_id}", result)
                r.expire(f"lawgerr:result:{subtask_id}", 3600)
                print(f"[Axel] Finished task {subtask_id}.")
        except Exception as e:
            print(f"[Axel] Worker error: {e}")
            time.sleep(5)

if __name__ == "__main__":
    if len(sys.argv) > 1:
        task = " ".join(sys.argv[1:])
        print(run(task))
    else:
        worker()
