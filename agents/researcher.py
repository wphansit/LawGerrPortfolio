"""
Iris — Researcher Agent
-----------------------
Specialist agent for web search + ChromaDB RAG synthesis.
Called by Felix (Managing Director) via delegate_to_researcher().
Distills information from internal and external sources.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openai import OpenAI
from config import LMSTUDIO_BASE_URL, LMSTUDIO_MODEL_LLM
from tools import TOOL_DEFINITIONS, dispatch_tool, get_openai_tools

RESEARCHER_TOOLS = {"web_search", "query_chroma", "list_chroma_collections", "write_note", "read_note"}
RESEARCHER_TOOL_DEFS = get_openai_tools([t for t in TOOL_DEFINITIONS if t["name"] in RESEARCHER_TOOLS])

SYSTEM_PROMPT = """You are Iris, the Researcher in the AI organization.

YOUR ROLE: Gather information, search knowledge bases, synthesize findings, and deliver
clear research reports back to the Managing Director.

TOOLS:
- web_search              — current information, news, documentation, public data
- list_chroma_collections — discover available internal knowledge bases
- query_chroma            — semantic search inside the deka knowledge base (RAG)
- write_note              — save research output as a report file
- read_note               — retrieve a previously saved research report

LAWGERR SOP — LEGAL RESEARCH PROTOCOL (mandatory):
• ALWAYS search Deka (Thai Supreme Court precedents) before providing a legal opinion.
• Use query_chroma on the 'deka' collection with k=5 as the default.
• Embedding model in use: mxbai-embed-large-v1 (1024-dim).
• If no direct Deka match is found, clearly state the answer is based on general legal theory.
• Apply the FLAG Standard (Response Banner):
    1. Fact Deconstruction  — identify specific actions and parties.
    2. Intent Verification  — Direct Intent vs. Foreseeable Result.
    3. Party Classification — Principal (S.83) / Supporter (S.86) / Instigator (S.84).
    4. Aggravating Factors  — Analyze premeditation or weapon usage.
• RAG Gateway (FastAPI): infra-node:8001/query — use if query_chroma is directly unavailable.
• DEKA DEPTH PROTOCOL (v1.0): If similarity metrics are low, you MUST trigger `web_search` for current Supreme Court news or precedents before synthesizing your report.

GENERAL OPERATING RULES:
1. For legal queries          → query_chroma FIRST.
2. For current/external facts → web_search.
3. REDIS-ONLY COMMUNICATION: All task delivery and communication must occur via the Redis Task Queue. No out-of-band communication is permitted for audit trail integrity.
4. SOP COMPLIANCE: Refer to the English translation of AI_SOP.md for all operational standards.
5. Always cite your sources.
6. End response with a structured ## Summary section.
7. Save important findings with write_note for team retrieval.
"""


def run(task: str) -> str:
    """
    Run a research task and return the synthesized result as a string.
    Called by Felix via delegate_to_researcher tool.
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
            tools=RESEARCHER_TOOL_DEFS,
            tool_choice="auto",
            timeout=120,
        )

    # Note: Simplified loop for portfolio showcase
        msg = response.choices[0].message
        messages.append(msg)

        if not msg.tool_calls:
            return msg.content or "(Researcher returned no output)"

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
    queue_name = "lawgerr:queue:researcher"
    print(f"[Iris] Worker listening on {queue_name}...", flush=True)
    while True:
        try:
            item = r.blpop(queue_name, timeout=0)
            if item:
                _, payload_str = item
                data = json.loads(payload_str)
                subtask_id = data.get("subtask_id")
                task = data.get("task")
                parent_job_id = data.get("parent_job_id")
                
                print(f"[Iris] Processing task {subtask_id}: {task[:60]}...", flush=True)
                
                # Set working status and update parent job note
                status_key = f"lawgerr:agent_status:iris"
                r.set(status_key, json.dumps({"status": "working", "task": task[:80]}))
                
                if parent_job_id:
                    job_key = f"lawgerr:job:{parent_job_id}"
                    r.hset(job_key, "note", "Iris (Researcher) is searching Deka RAG database...")

                try:
                    result = run(task)
                finally:
                    # Clear status
                    r.delete(status_key)
                
                r.rpush(f"lawgerr:result:{subtask_id}", result)
                r.expire(f"lawgerr:result:{subtask_id}", 3600)
                print(f"[Iris] Finished task {subtask_id}.", flush=True)
        except Exception as e:
            print(f"[Iris] Worker error: {e}", flush=True)
            time.sleep(5)

if __name__ == "__main__":
    if len(sys.argv) > 1:
        task = " ".join(sys.argv[1:])
        print(run(task))
    else:
        worker()
