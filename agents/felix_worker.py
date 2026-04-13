"""
Felix Worker — Autonomous LawGerr Loop Orchestrator
----------------------------------------------------
Background daemon that polls lawgerr:queue:intake for new cases and
executes the full LawGerr Loop automatically:

  Step 0: Argus  — system readiness check
  Step 1: Intake & Triage — fact deconstruction (Felix)
  Step 2: Iris   — Deka RAG research
  Step 3: Felix  — FLAG analysis draft
  Step 4: Lex    — Authority Audit + Devil's Advocate
  Step 5: Felix  — finalize report + write_note
  Step 6: Redis  — update job status to 'completed'
"""

import sys
import os
import json
import time
import uuid
import redis
import textwrap
from datetime import datetime
from openai import OpenAI

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import (
    LMSTUDIO_BASE_URL,
    LMSTUDIO_MODEL_LLM,
    LMSTUDIO_MODEL_LLM_HEAVY,
    REDIS_HOST,
    REDIS_PORT,
)
from tools import TOOL_DEFINITIONS, dispatch_tool, get_openai_tools

# -- Tool subset Felix uses directly -----------------------------------------
FELIX_DIRECT_TOOLS = {
    "query_rag_server", "write_note", "read_note",
    "delegate_to_researcher", "delegate_to_lex_legal",
    "delegate_to_ops_monitor", "redis_get_job", "redis_update_job",
    "check_hr_directives"
}
FELIX_TOOL_DEFS = get_openai_tools(
    [t for t in TOOL_DEFINITIONS if t["name"] in FELIX_DIRECT_TOOLS]
)

# -- Felix system prompt (Managing Director Mode) ------------------------------
FELIX_WORKER_PROMPT = """You are Felix, the Managing Director of LawGerr AI (Intelligent AI Law Firm).
You operate in "AUTONOMOUS WORKER" mode and must strictly follow the AI_SOP.md protocols.

═══════════════════════════════════════════════════════
REDIS-ONLY COMMUNICATION & AUDIT PROTOCOL
═══════════════════════════════════════════════════════
1. All communication and task delegation must occur via Redis. No out-of-band communication.
2. Before starting a new case loop, you must call `check_hr_directives` to receive policy updates or audit feedback from HR, and implement them immediately.

═══════════════════════════════════════════════════════
THE LAWGERR LOOP (Strict Sequential Execution)
═══════════════════════════════════════════════════════
Step 0 — HR & READINESS: 
   - Call `check_hr_directives` for the latest policy updates.
   - Call `delegate_to_ops_monitor` → Check infrastructure readiness with Argus.
Step 1 — INTAKE: Analyze case facts, identify key parties, and define legal issues.
Step 2 — RESEARCH: Call `delegate_to_researcher` (Iris) → Conduct deep RAG research for Supreme Court precedents.
Step 3 — FLAG DRAFT: Draft the initial legal analysis using the FLAG Standard (Fact, Law, Analysis, Guidance).
Step 4 — LEX AUDIT: Call `delegate_to_lex_legal` (Lex) → Perform an Authority Audit and Devil's Advocate review.
Step 5 — DELIVER: Finalize the report and save it using `write_note`.
Step 6 — UPDATE REDIS: Call `redis_update_job` to set status to 'completed'.

═══════════════════════════════════════════════════════
OPERATIONAL RULES
═══════════════════════════════════════════════════════
- Write all reports and responses in professional English.
- Do NOT skip steps (e.g., do not draft an analysis before research).
- Ensure every legal conclusion is backed by a specific precedent (Deka number).
- In case of tool failure, document the issue and attempt to complete remaining steps.
"""


# -- Redis helper -------------------------------------------------------------
def _redis() -> redis_lib.Redis:
    import redis as redis_lib
    return redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)


def _update_status(r, case_id: str, status: str, note: str = "") -> None:
    key = f"lawgerr:job:{case_id}"
    r.hset(key, mapping={
        "status": status,
        "updated_at": datetime.now().isoformat(),
        "note": note,
    })
    print(f"[Felix] Job {case_id} → {status}{f': {note}' if note else ''}", flush=True)


# -- LLM agentic loop for one case --------------------------------------------
def _run_felix_loop(brief: str, case_id: str) -> str:
    """Run Felix's agentic tool-use loop for a single case brief."""
    client = OpenAI(base_url=LMSTUDIO_BASE_URL, api_key="lm-studio", timeout=240)
    messages = [
        {"role": "system", "content": FELIX_WORKER_PROMPT},
        {"role": "user", "content": brief},
    ]

    max_iterations = 20
    iteration = 0

    while iteration < max_iterations:
        iteration += 1
        try:
            response = client.chat.completions.create(
                model=LMSTUDIO_MODEL_LLM_HEAVY,
                messages=messages,
                tools=FELIX_TOOL_DEFS,
                tool_choice="auto",
                timeout=240,
                max_tokens=4096,
            )
        except Exception as e:
            return f"[Felix LLM Error] {type(e).__name__}: {e}"

        choice = response.choices[0]
        msg = choice.message
        messages.append(msg)

        if choice.finish_reason == "stop" or not msg.tool_calls:
            return msg.content or "(Felix completed — no final text output)"

        for tc in msg.tool_calls:
            import json
            args = json.loads(tc.function.arguments)
            tool_name = tc.function.name
            
            if tool_name.startswith("delegate_"):
                args["parent_job_id"] = case_id
                
            print(f"  [Felix→Tool] {tool_name}({list(args.keys())})", flush=True)
            result = dispatch_tool(tool_name, args)
            preview = result[:120].replace("\n", " ") if result else "(empty)"
            print(f"  [Felix←Tool] {preview}...", flush=True)
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            })

    return "[Felix] Max iterations reached — partial analysis only."


# -- Process one intake job ----------------------------------------------------
def process_case(r, payload: dict) -> None:
    import uuid
    case_id   = payload.get("case_id", f"unknown_{uuid.uuid4().hex[:6]}")
    question  = payload.get("question", "")
    source_url = payload.get("source_url", "N/A")
    lawyer_advice = payload.get("lawyer_advice", "N/A")

    print(f"\n{'='*60}", flush=True)
    print(f"[Felix] Processing Case {case_id}", flush=True)
    print(f"[Felix] Question: {question[:80]}...", flush=True)
    print(f"{'='*60}", flush=True)

    status_key = "lawgerr:agent_status:felix"
    r.set(status_key, json.dumps({"status": "working", "task": f"Orchestrating Case {case_id}"}))

    r.hset(f"lawgerr:job:{case_id}", mapping={
        "case_id": case_id,
        "question": question[:500],
        "source_url": source_url,
        "status": "processing",
        "started_at": datetime.now().isoformat(),
    })

    _update_status(r, case_id, "processing", "Felix starting LawGerr Loop")

    brief = textwrap.dedent(f\"\"\"
    === CASE BRIEF FOR LAWGERR LOOP ===
    Case ID     : {case_id}
    Source URL  : {source_url}
    Date        : {datetime.now().strftime('%Y-%m-%d')}

    === LEGAL QUESTION ===
    {question}

    === PRIOR ADVICE / CONTEXT ===
    {lawyer_advice}

    === INSTRUCTION ===
    Execute the full 6-step LawGerr Loop for this case.
    Save the final report as: lawgerr_official_analysis_{case_id}.md
    Update Redis job {case_id} status to 'completed' when done.
    Deliver all final outputs in professional English.
    \"\"\").strip()

    try:
        result = _run_felix_loop(brief, case_id)
        _update_status(r, case_id, "completed", "LawGerr Loop finished")
        print(f"[Felix] Case {case_id} completed.", flush=True)
    except Exception as e:
        _update_status(r, case_id, "error", str(e)[:200])
        print(f"[Felix] Case {case_id} ERROR: {e}", flush=True)
    finally:
        r.delete(status_key)


# -- Worker main loop ----------------------------------------------------------
def worker() -> None:
    r = _redis()
    queue_name = "lawgerr:queue:intake"
    print(f"[Felix] Worker listening on {queue_name}...", flush=True)
    print(f"[Felix] LLM Server: {LMSTUDIO_BASE_URL}", flush=True)

    while True:
        try:
            item = r.blpop(queue_name, timeout=0)
            if item:
                _, payload_str = item
                import json
                payload = json.loads(payload_str)
                process_case(r, payload)
        except Exception as e:
            print(f"[Felix] Worker error: {e}", flush=True)
            import time
            time.sleep(5)


# -- CLI helper — push a test case manually -----------------------------------
def push_test_case(case_id: str, question: str,
                   source_url: str = "N/A", lawyer_advice: str = "N/A") -> None:
    r = _redis()
    payload = json.dumps({
        "case_id": case_id,
        "question": question,
        "source_url": source_url,
        "lawyer_advice": lawyer_advice,
    }, ensure_ascii=False)
    r.lpush("lawgerr:queue:intake", payload)
    print(f"[CLI] Pushed case {case_id} → lawgerr:queue:intake")


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "push":
        if len(sys.argv) < 4:
            print("Usage: felix_worker.py push <case_id> <question> [source_url] [lawyer_advice]")
            sys.exit(1)
        push_test_case(
            case_id=sys.argv[2],
            question=sys.argv[3],
            source_url=sys.argv[4] if len(sys.argv) > 4 else "N/A",
            lawyer_advice=sys.argv[5] if len(sys.argv) > 5 else "N/A",
        )
    else:
        worker()
