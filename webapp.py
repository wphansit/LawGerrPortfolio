"""
LawGerr Customer Support Web Application
-----------------------------------------
FastAPI backend for the customer-facing legal support chat interface.

Services used:
  - LLM Server  → conversational LLM (Echo front-line chat model)
  - Infra Node  → Knowledge base (RAG) and Job Queue (Redis)

Run:
  pip install fastapi uvicorn openai requests redis python-dotenv
  python webapp.py
"""

import json
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import redis as redis_lib
import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI
from pydantic import BaseModel
import asyncio
from linebot.v3 import WebhookHandler
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.messaging import (
    Configuration, 
    ApiClient, 
    MessagingApi, 
    ReplyMessageRequest, 
    TextMessage,
    FlexMessage,
    FlexContainer,
    QuickReply,
    QuickReplyItem,
    MessageAction
)
from linebot.v3.webhooks import MessageEvent, TextMessageContent, FollowEvent

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import (
    LMSTUDIO_BASE_URL,
    LMSTUDIO_MODEL_CHAT,
    RAG_SERVER_URL,
    REDIS_HOST,
    REDIS_PORT,
    LINE_CHANNEL_SECRET,
    LINE_CHANNEL_ACCESS_TOKEN,
    WEBAPP_URL
)
from agents.echo_core import ask_echo

# -- App Setup -----------------------------------------------------------------
app = FastAPI(title="LawGerr Customer Support", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# -- LINE Bot Setup -----------------------------------------------------------
line_configuration = Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN)
line_handler = WebhookHandler(LINE_CHANNEL_SECRET)

# -- UI Helpers (LINE) --------------------------------------------------------
def get_quick_replies():
    return QuickReply(items=[
        QuickReplyItem(action=MessageAction(label="💬 General Inquiry", text="General Inquiry")),
        QuickReplyItem(action=MessageAction(label="⚖️ Open Case Analysis", text="Open Case Analysis")),
    ])

def get_main_menu_flex():
    logo_url = f"{WEBAPP_URL}/static/logo.png"
    flex_json = {
        "type": "bubble",
        "hero": {"type": "image", "url": logo_url, "size": "full", "aspectRatio": "1:1", "aspectMode": "cover"},
        "body": {
            "type": "box", "layout": "vertical", "contents": [
                {"type": "text", "text": "LawGerr AI Law Firm", "weight": "bold", "size": "xl", "color": "#111111"},
                {"type": "text", "text": "Welcome to our Intelligent Legal Portal", "size": "md", "color": "#666666", "margin": "md"}
            ]
        },
        "footer": {
            "type": "box", "layout": "vertical", "spacing": "sm", "contents": [
                {"type": "button", "style": "primary", "height": "sm", "color": "#002D62", "action": {"type": "message", "label": "💬 General Inquiry", "text": "General Inquiry"}},
                {"type": "button", "style": "primary", "height": "sm", "color": "#D4AF37", "action": {"type": "message", "label": "⚖️ Open Case Analysis", "text": "Open Case Analysis"}}
            ]
        }
    }
    return FlexMessage(alt_text="LawGerr Main Menu", contents=FlexContainer.from_json(json.dumps(flex_json)))

def get_intake_form_flex():
    logo_url = f"{WEBAPP_URL}/static/logo.png"
    flex_json = {
        "type": "bubble",
        "header": {"type": "box", "layout": "vertical", "contents": [{"type": "text", "text": "📝 Case Intake Form", "weight": "bold", "size": "lg", "color": "#D4AF37"}]},
        "hero": {"type": "image", "url": logo_url, "size": "full", "aspectRatio": "20:13", "aspectMode": "cover"},
        "body": {
            "type": "box", "layout": "vertical", "spacing": "md", "contents": [
                {"type": "text", "text": "Please provide the following details:", "size": "sm", "color": "#111111", "wrap": True},
                {"type": "box", "layout": "vertical", "margin": "lg", "spacing": "sm", "contents": [
                    {"type": "text", "text": "• Description of the event", "size": "sm", "color": "#444444"},
                    {"type": "text", "text": "• Desired legal outcome", "size": "sm", "color": "#444444"},
                    {"type": "text", "text": "• Name and contact info", "size": "sm", "color": "#444444"}
                ]},
                {"type": "text", "text": "👇 Type your details below. Echo will open a case for you immediately.", "size": "xs", "color": "#888888", "margin": "xl", "wrap": True}
            ]
        }
    }
    return FlexMessage(alt_text="LawGerr Intake Form", contents=FlexContainer.from_json(json.dumps(flex_json)))

# -- Echo (Customer-Facing) System Prompt -------------------------------------
ECHO_SYSTEM_PROMPT = """You are Echo, the professional customer service assistant for LawGerr, a leading AI Law Firm.

Your Role:
- Provide initial English responses to general legal inquiries.
- Reference retrieved precedents (Deka) to ground your analysis.
- Recommend "Full Case Analysis" for complex matters.
- Never provide a final legal verdict — advise consulting a human attorney for critical decisions.

Response Rules:
- Always respond in English.
- Maintain a professional, helpful, and concise tone.
- If relevant precedents are found, cite the Deka number.
- End with a clear recommendation on the next steps."""

# -- Helpers -------------------------------------------------------------------
def _redis() -> redis_lib.Redis:
    return redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)


def _query_rag(question: str, top_k: int = 3) -> tuple[str, list]:
    """Query RAG server; returns (formatted_context, source_snippets)."""
    try:
        resp = requests.post(
            f"{RAG_SERVER_URL}/query",
            json={"question": question, "top_k": top_k},
            timeout=12,
        )
        if resp.status_code != 200:
            return "", []
        data = resp.json()
        results = data.get("results", data.get("documents", []))
        snippets = []
        for item in results[:top_k]:
            text = item.get("text", item.get("content", str(item)))
            snippets.append(text[:300])
        if not snippets:
            return "", []
        context = "\n\n### Relevant Precedents from Database:\n" + "\n---\n".join(
            f"[{i + 1}] {s}" for i, s in enumerate(snippets)
        )
        return context, snippets
    except Exception:
        return "", []


# -- Pydantic Models -----------------------------------------------------------
class ChatMessage(BaseModel):
    role: str  # "user" | "assistant"
    content: str


class ChatRequest(BaseModel):
    message: str
    history: Optional[List[ChatMessage]] = []
    session_id: Optional[str] = None


class ChatResponse(BaseModel):
    reply: str
    session_id: str
    sources: List[str] = []
    rag_available: bool = True


class CaseSubmitRequest(BaseModel):
    question: str
    name: Optional[str] = None
    contact: Optional[str] = None
    lawyer_advice: Optional[str] = None


class CaseSubmitResponse(BaseModel):
    case_id: str
    message: str


class CaseStatusResponse(BaseModel):
    case_id: str
    status: str
    note: str
    updated_at: str
    question_preview: str = ""


# -- LINE Routes & Handlers --------------------------------------------------
@app.post("/callback")
async def line_callback(request: Request):
    signature = request.headers.get('X-Line-Signature')
    if not signature:
        raise HTTPException(status_code=400, detail="Missing signature")
    body = await request.body()
    try:
        line_handler.handle(body.decode("utf-8"), signature)
    except InvalidSignatureError:
        raise HTTPException(status_code=400, detail="Invalid signature")
    except Exception as e:
        print(f"[LINE Webhook Error] {e}")
        raise HTTPException(status_code=500, detail="Internal Server Error")
    return 'OK'

@line_handler.add(FollowEvent)
def handle_line_follow(event: FollowEvent):
    with ApiClient(line_configuration) as api_client:
        line_bot_api = MessagingApi(api_client)
        line_bot_api.reply_message(ReplyMessageRequest(reply_token=event.reply_token, messages=[get_main_menu_flex()]))

@line_handler.add(MessageEvent, message=TextMessageContent)
def handle_line_message(event: MessageEvent):
    user_id = event.source.user_id
    user_input = event.message.text
    if user_input.strip() == "Open Case Analysis":
        r = _redis()
        r.setex(f"lawgerr:user_state:{user_id}", 3600, "AWAITING_CASE_INTAKE")
        with ApiClient(line_configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            line_bot_api.reply_message(ReplyMessageRequest(reply_token=event.reply_token, messages=[get_intake_form_flex()]))
        return
    loop = asyncio.get_event_loop()
    loop.create_task(process_line_reply(event.reply_token, user_id, user_input))

async def process_line_reply(reply_token, user_id, user_input):
    try:
        reply_text = await ask_echo(user_id, user_input, f"User_{user_id[:6]}", platform="line")
        if "ID: DS" in reply_text:
            import re
            m = re.search(r"ID: (DS\w+)", reply_text)
            if m: reply_text += f"\n\n🔗 Track status at:\n{WEBAPP_URL}/?case_id={m.group(1)}"
        with ApiClient(line_configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            line_bot_api.reply_message(ReplyMessageRequest(reply_token=reply_token, messages=[TextMessage(text=reply_text, quick_reply=get_quick_replies())]))
    except Exception as e:
        print(f"[LINE Audit] Error: {e}")

# -- Routes --------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def root():
    html_path = STATIC_DIR / "index.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    session_id = req.session_id or uuid.uuid4().hex[:12]

    # 1. RAG lookup
    rag_context, sources = _query_rag(req.message)
    rag_available = bool(sources)

    # 2. Build conversation messages
    messages = [{"role": "system", "content": ECHO_SYSTEM_PROMPT}]
    for h in (req.history or [])[-6:]:   # last 3 turns for context
        messages.append({"role": h.role, "content": h.content})

    user_content = req.message
    if rag_context:
        user_content += rag_context
    messages.append({"role": "user", "content": user_content})

    # 3. LLM call
    try:
        client = OpenAI(base_url=LMSTUDIO_BASE_URL, api_key="lm-studio", timeout=60)
        response = client.chat.completions.create(
            model=LMSTUDIO_MODEL_CHAT,
            messages=messages,
            max_tokens=1024,
            temperature=0.3,
        )
        reply = response.choices[0].message.content or "Sorry, I am unable to process your request at this time."
    except Exception as e:
        reply = (
            f"Sorry, the AI system is currently unavailable. Please try again later.\n\n"
            f"_(If the issue persists, please submit a case via the 'Open Case Analysis' form.)_"
        )

    return ChatResponse(
        reply=reply,
        session_id=session_id,
        sources=sources,
        rag_available=rag_available,
    )


@app.post("/api/submit", response_model=CaseSubmitResponse)
async def submit_case(req: CaseSubmitRequest):
    case_id = f"WEB{datetime.now().strftime('%y%m%d')}{uuid.uuid4().hex[:4].upper()}"

    try:
        r = _redis()
        payload = json.dumps(
            {
                "case_id": case_id,
                "question": req.question,
                "source_url": f"web_portal:{req.contact or 'anonymous'}",
                "lawyer_advice": req.lawyer_advice or "N/A",
            },
            ensure_ascii=False,
        )
        r.lpush("lawgerr:queue:intake", payload)
        r.hset(
            f"lawgerr:job:{case_id}",
            mapping={
                "case_id": case_id,
                "status": "queued",
                "submitted_at": datetime.now().isoformat(),
                "updated_at": datetime.now().isoformat(),
                "question": req.question[:400],
                "note": "Waiting for AI analysis queue",
            },
        )
        return CaseSubmitResponse(
            case_id=case_id,
            message=f"Case submitted successfully. Reference ID: {case_id}",
        )
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Failed to submit case: {e}")


@app.get("/api/status/{case_id}", response_model=CaseStatusResponse)
async def get_status(case_id: str):
    try:
        r = _redis()
        data = r.hgetall(f"lawgerr:job:{case_id}")
        if not data:
            raise HTTPException(status_code=404, detail=f"Case {case_id} not found")
        return CaseStatusResponse(
            case_id=case_id,
            status=data.get("status", "unknown"),
            note=data.get("note", ""),
            updated_at=data.get("updated_at", data.get("submitted_at", "")),
            question_preview=data.get("question", "")[:120],
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Error: {e}")


@app.get("/api/report/{case_id}")
async def get_report(case_id: str):
    """Return the markdown report for a completed case."""
    safe_id = "".join(c for c in case_id if c.isalnum() or c in "_-")
    if not safe_id:
        raise HTTPException(status_code=400, detail="Invalid case ID")

    filename = f"lawgerr_official_analysis_{safe_id}.md"

    # 1. Redis lookup
    try:
        content = _redis().get(f"lawgerr:report:{safe_id}")
        if content:
            return {"case_id": case_id, "content": content, "filename": filename}
    except Exception:
        pass

    # 2. Local fallback
    candidate = Path(__file__).parent / "reports" / filename
    if candidate.exists():
        content = candidate.read_text(encoding="utf-8")
        return {"case_id": case_id, "content": content, "filename": filename}

    raise HTTPException(
        status_code=404,
        detail=f"Report for case {case_id} not found. Please ensure the analysis is complete."
    )


@app.get("/api/health")
async def health():
    status = {"api": "ok", "rag": False, "redis": False, "llm": False}
    try:
        requests.get(f"{RAG_SERVER_URL}/health", timeout=3)
        status["rag"] = True
    except Exception:
        pass
    try:
        _redis().ping()
        status["redis"] = True
    except Exception:
        pass
    try:
        client = OpenAI(base_url=LMSTUDIO_BASE_URL, api_key="lm-studio", timeout=5)
        client.models.list()
        status["llm"] = True
    except Exception:
        pass
    return status


# -- Entry Point ---------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    print(f"LawGerr Unified Portal — starting on {WEBAPP_URL}")
    uvicorn.run("webapp:app", host="0.0.0.0", port=7860, reload=False)
