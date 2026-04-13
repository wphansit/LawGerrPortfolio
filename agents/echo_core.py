"""
Echo Core — AI Triage Logic
---------------------------
Shared logic for Discord, LINE, and other relay agents.
Handles session memory, OpenAI tool calls, and English localization.
"""

import os
import json
import redis
import asyncio
from openai import AsyncOpenAI
from config import (
    REDIS_HOST, 
    REDIS_PORT, 
    LMSTUDIO_MINI_URL, 
    LMSTUDIO_MODEL_CHAT
)
from tools import TOOL_DEFINITIONS, dispatch_tool, get_openai_tools

ECHO_TRIAGE_PROMPT = """You are Echo, the intelligent customer service assistant for LawGerr, an AI-powered Law Firm.

Your role is to welcome clients, provide initial legal guidance, and screen cases for in-depth analysis.

Operating Guidelines:
1. Provide fast, professional, and helpful responses in English.
2. Search Precedents: You have access to a database of over 50,000 Supreme Court (Deka) rulings. Always use `query_rag_server` or `query_chroma` to find relevant information before answering.
3. Case Intake: For complex matters, use the `redis_push_intake` tool to submit the case into the LawGerr Loop for deep research and audit.
4. Issue Case ID: Once a case is opened, provide the Case ID and briefly explain the 6-step analysis process.
5. Check Status: Use `redis_get_job` to check the status of an existing case if a user provides a Case ID.
6. General Search: Use `web_search` for current events or external information.

Maintain a professional and empathetic tone as a front-line representative of LawGerr."""

# Use a subset of tools appropriate for a front-line dispatcher
ECHO_TOOLS = {
    "redis_push_intake", "redis_get_job", "web_search", "query_rag_server", "query_chroma"
}
OPENAI_TOOLS = get_openai_tools([t for t in TOOL_DEFINITIONS if t["name"] in ECHO_TOOLS])

# -- Redis client --------------------------------------------------------------
def _redis():
    return redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)

# -- Per-session memory --------------------------------------------------------
sessions: dict[str, list] = {}
MAX_SESSION_HISTORY = 16

async def ask_echo(session_id: str, user_input: str, author_name: str, platform: str = "discord") -> str:
    """
    Run Echo's front-line triage loop for a given session.
    """
    if session_id not in sessions:
        sessions[session_id] = [{"role": "system", "content": ECHO_TRIAGE_PROMPT}]

    # Update agent status in Redis
    r = _redis()
    status_key = "lawgerr:agent_status:echo"
    snippet = user_input[:45] + "..." if len(user_input) > 45 else user_input
    
    # Track status on the dashboard
    r.set(status_key, json.dumps({
        "status": "working", 
        "task": f"💬 [{platform}:{author_name}]: {snippet}"
    }))

    # Check for State-Based Actions (Form Intake)
    state_key = f"lawgerr:user_state:{session_id}"
    current_state = r.get(state_key)
    
    if current_state == "AWAITING_CASE_INTAKE":
        from tools import redis_push_intake, validate_legal_relevance
        
        # Pre-gate check
        if not validate_legal_relevance(user_input):
            reply_text = (
                "❌ **Case Rejection: Initial Screening Failed**\n\n"
                "The system has detected that the input may not contain high legal relevance or is too ambiguous. "
                "Please provide specific facts and the legal outcome you are seeking so our AI team can assist you."
            )
        else:
            reply_text = redis_push_intake(
                question=user_input, 
                source=f"{platform}:{author_name}"
            )
        
        r.delete(state_key)
        r.delete(status_key)
        return reply_text

    # Intercept specific button commands
    if user_input.strip() == "General Inquiry":
        reply_text = "I'm here to help! Feel free to ask any legal questions or have me search for relevant precedents. How can I assist you today?"
        r.delete(status_key)
        return reply_text
    
    if user_input.strip() == "Open Case Analysis":
        reply_text = (
            "Certainly! To ensure our legal team can analyze your case accurately, please provide the following details:\n\n"
            "1. A summary of what happened.\n"
            "2. Your desired goal (e.g., litigation, settlement).\n"
            "3. Your name and contact information.\n\n"
            "Once I receive this information, I will immediately submit it to the LawGerr Loop for analysis."
        )
        r.delete(status_key)
        return reply_text

    session = sessions[session_id]
    session.append({"role": "user", "content": user_input})

    # Sliding Window: Keep System Prompt + last N messages
    if len(session) > MAX_SESSION_HISTORY:
        session = [session[0]] + session[-(MAX_SESSION_HISTORY - 1):]
        sessions[session_id] = session

    client = AsyncOpenAI(base_url=LMSTUDIO_MINI_URL, api_key="lm-studio")
    loop = asyncio.get_event_loop()

    try:
        while True:
            response = await client.chat.completions.create(
                model=LMSTUDIO_MODEL_CHAT,
                messages=session,
                tools=OPENAI_TOOLS,
                tool_choice="auto",
            )

            msg = response.choices[0].message
            session.append(msg)

            if not msg.tool_calls:
                return msg.content or "(Echo has no response)"

            for tc in msg.tool_calls:
                args = json.loads(tc.function.arguments)
                tool_name = tc.function.name
                print(f"  [Echo→Tool] {tool_name}({list(args.keys())})")
                result = await loop.run_in_executor(None, dispatch_tool, tool_name, args)
                session.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })
    finally:
        r.delete(status_key)
