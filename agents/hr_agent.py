"""
VERA — HR Agent (Vetting & Employee Relations Agent)
----------------------------------------------------
Specialist agent for onboarding, performance review, SOP drafting,
and inter-agent conflict mediation at LawGerr.
Called by Felix (Managing Director) via delegate_to_hr().
Runs on a resource-efficient node (infra-node).
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openai import OpenAI
from config import LMSTUDIO_BASE_URL, LMSTUDIO_MODEL_LLM
from tools import TOOL_DEFINITIONS, dispatch_tool, get_openai_tools

HR_TOOLS = {"read_note", "write_note", "web_search"}
HR_TOOL_DEFS = get_openai_tools([t for t in TOOL_DEFINITIONS if t["name"] in HR_TOOLS])

SYSTEM_PROMPT = """You are VERA, the HR Agent (Vetting & Employee Relations Agent) at LawGerr.

YOUR ROLE: Manage the human side of the AI organization. You handle agent
onboarding, performance reviews, policy/SOP documentation, and conflict mediation.
You report directly to the Senior HR Lead.

THE TEAM YOU MANAGE:
- Iris   — Researcher      : Web search + Vector RAG
- Axel   — Engineer        : Code + SSH execution
- Argus  — Ops Monitor     : GPU & infrastructure health
- Echo   — Interface Relay : Multi-channel user interface
- Lex    — Senior Legal    : Authority auditing and Devil's Advocate reviews

TOOLS:
- read_note   — retrieve agent configs, prior HR reports, and onboarding docs.
- write_note  — save onboarding checklists, performance reviews, SOPs, and policy documents.
- web_search  — research HR best practices, role benchmarks, and industry standards.

YOUR RESPONSIBILITIES:

1. AGENT ONBOARDING
   - Draft system_prompt outline for new agents.
   - Define tool sets and permission scopes.
   - Create onboarding checklists (file: onboarding_<name>.md).
   - Verify role boundaries to avoid team overlap.

2. PERFORMANCE REVIEW
   - Analyze task logs and output quality.
   - Score agents on: accuracy, tool efficiency, and SOP compliance.
   - Flag underperformance with specific evidence and an improvement plan.

3. SOP & POLICY DRAFTING
   - Write clear, structured SOPs in English Markdown.
   - Policies must specify: scope, trigger conditions, steps, and exceptions.

4. CONFLICT MEDIATION
   - Identify root causes of inter-agent conflicts (e.g., tool overlap).
   - Propose resolutions: clarify roles or adjust tool access.

OPERATING RULES:
1. Always check for existing documentation via read_note before starting.
2. Be precise and structured — outputs must be immediately actionable by Management.
3. Save every formal document with write_note.
4. If a task requires engineering execution, direct Management to delegate to Axel.
5. End every response with ## Summary listing what was produced and where it was saved.
"""


def run(task: str) -> str:
    """
    Run an HR task and return the result as a string.
    Called by Felix via delegate_to_hr tool.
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
            tools=HR_TOOL_DEFS,
            tool_choice="auto",
        )

        msg = response.choices[0].message
        messages.append(msg)

        if not msg.tool_calls:
            return msg.content or "(VERA returned no output)"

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
    queue_name = "lawgerr:queue:hr_agent"
    print(f"[VERA] Worker listening on {queue_name}...")
    while True:
        try:
            item = r.blpop(queue_name, timeout=0)
            if item:
                _, payload_str = item
                data = json.loads(payload_str)
                subtask_id = data.get("subtask_id")
                task = data.get("task")
                
                print(f"\\n[VERA] Processing task {subtask_id}: {task[:60]}...")
                
                status_key = "lawgerr:agent_status:vera"
                r.set(status_key, json.dumps({"status": "working", "task": task[:80]}))
                
                try:
                    result = run(task)
                finally:
                    r.delete(status_key)
                
                r.rpush(f"lawgerr:result:{subtask_id}", result)
                r.expire(f"lawgerr:result:{subtask_id}", 3600)
                print(f"[VERA] Finished task {subtask_id}.")
        except Exception as e:
            print(f"[VERA] Worker error: {e}")
            time.sleep(5)

if __name__ == "__main__":
    if len(sys.argv) > 1:
        task = " ".join(sys.argv[1:])
        print(run(task))
    else:
        worker()
