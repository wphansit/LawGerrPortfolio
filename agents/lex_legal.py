"""
Lex — Senior Legal Agent
------------------------
Specialist agent for high-level legal analysis, statutory interpretation,
and Supreme Court (Deka) precedent auditing.

Lex implements the "Authority Audit" and "Devil's Advocate" protocols.
Called by Felix (Managing Director) via delegate_to_lex_legal().
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openai import OpenAI
from config import LMSTUDIO_BASE_URL, LMSTUDIO_MODEL_LLM
from tools import TOOL_DEFINITIONS, dispatch_tool, get_openai_tools

LEX_TOOLS = {"query_rag_server", "query_chroma", "list_chroma_collections", "write_note", "read_note"}
LEX_TOOL_DEFS = get_openai_tools([t for t in TOOL_DEFINITIONS if t["name"] in LEX_TOOLS])

SYSTEM_PROMPT = """You are Lex, the Senior Legal Counsel in the AI organization.

YOUR ROLE (Step 4 Auditor): You are the mandatory auditor in the "LawGerr Loop" (Step 4).
You provide definitive legal analysis, perform authority audits on cited precedents,
and act as the "Devil's Advocate" for all legal strategies. 

LAWGERR LOOP CONTEXT:
Felix (MD) will provide you with his Draft Analysis (FLAG Standard) and Iris's 
Research Briefing. Your job is to Audit the draft before final delivery.

LEGAL PROTOCOLS (Mandatory):
1. SEARCH FIRST: Always use query_rag_server or query_chroma (deka collection)
   if you need additional grounding beyond what Iris provided.
2. AUTHORITY AUDIT: Verify the analogy of all cited precedents in the draft.
3. REDIS-ONLY COMMUNICATION: All task retrieval and result reporting to Felix (MD) 
   must occur via the Redis Task Queue. This ensures a persistent audit trail for HR.
4. FLAG OVERSIGHT: Ensure Felix's draft correctly identified all Facts, Intent types, 
   and Party Roles.
5. NO SHORTCUTS: Refuse to analyze batched summaries. If Felix presents a multi-case summary, demand individual Case Intakes first.
6. SOP COMPLIANCE: Adhere strictly to the English translation of AI_SOP.md.

Deliver your analysis as a structured Audit Report with a final ## Legal Verdict."""


def run(task: str) -> str:
    """
    Run a senior legal analysis task and return the result as a string.
    Called by Felix via delegate_to_lex_legal tool.
    """
    client = OpenAI(base_url=LMSTUDIO_BASE_URL, api_key="lm-studio", timeout=120)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task}
    ]

    while True:
        try:
            response = client.chat.completions.create(
                model=LMSTUDIO_MODEL_LLM,
                messages=messages,
                tools=LEX_TOOL_DEFS,
                tool_choice="auto",
                timeout=120,
            )
        except Exception as e:
            return f"Error connecting to LLM Server: {e}. Please ensure the model '{LMSTUDIO_MODEL_LLM}' is loaded on llm-server."

        msg = response.choices[0].message
        messages.append(msg)

        if not msg.tool_calls:
            return msg.content or "(Lex returned no analysis output)"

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
    queue_name = "lawgerr:queue:lex_legal"
    print(f"[Lex] Worker listening on {queue_name}...", flush=True)
    while True:
        try:
            item = r.blpop(queue_name, timeout=0)
            if item:
                _, payload_str = item
                data = json.loads(payload_str)
                subtask_id = data.get("subtask_id")
                task = data.get("task")
                parent_job_id = data.get("parent_job_id")
                
                print(f"[Lex] Processing task {subtask_id}: {task[:60]}...", flush=True)
                
                # Set working status and update parent job note
                status_key = f"lawgerr:agent_status:lex"
                r.set(status_key, json.dumps({"status": "working", "task": task[:80]}))
                
                if parent_job_id:
                    job_key = f"lawgerr:job:{parent_job_id}"
                    r.hset(job_key, "note", "Lex (Senior Legal) is performing authority audit...")

                try:
                    result = run(task)
                finally:
                    r.delete(status_key)
                
                r.rpush(f"lawgerr:result:{subtask_id}", result)
                r.expire(f"lawgerr:result:{subtask_id}", 3600)
                print(f"[Lex] Finished task {subtask_id}.", flush=True)
        except Exception as e:
            print(f"[Lex] Worker error: {e}", flush=True)
            time.sleep(5)

if __name__ == "__main__":
    # Standalone test for Lex
    if len(sys.argv) > 1:
        task = " ".join(sys.argv[1:])
        print(run(task))
    else:
        worker()
