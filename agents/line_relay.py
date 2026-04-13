"""
Echo — LINE Relay
-----------------
Bridges LINE Messaging API (LINE OA) to Echo Core for legal triage.
Runs a FastAPI server on LINE_WEBHOOK_PORT to receive events.
"""

import os
import sys
import json
import uvicorn
import asyncio
import redis
from fastapi import FastAPI, Request, HTTPException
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
from fastapi.staticfiles import StaticFiles
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import (
    LINE_CHANNEL_SECRET, 
    LINE_CHANNEL_ACCESS_TOKEN, 
    LINE_WEBHOOK_PORT, 
    WEBAPP_URL,
    REDIS_HOST,
    REDIS_PORT
)
from echo_core import ask_echo

# -- App Setup -----------------------------------------------------------------
app = FastAPI(title="LawGerr LINE Relay")

if not LINE_CHANNEL_SECRET or LINE_CHANNEL_SECRET == "YOUR_LINE_SECRET_HERE":
    print("WARNING: LINE_CHANNEL_SECRET not set correctly in config.py")

configuration = Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(LINE_CHANNEL_SECRET)

# -- Static Files (for Logo) ---------------------------------------------------
STATIC_DIR = Path(__file__).parent.parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# -- UI Helpers ----------------------------------------------------------------
def get_quick_replies():
    """Returns standard QuickReply chips for LawGerr."""
    return QuickReply(items=[
        QuickReplyItem(action=MessageAction(label="💬 General Inquiry", text="General Inquiry")),
        QuickReplyItem(action=MessageAction(label="⚖️ Open Case Analysis", text="Open Case Analysis")),
    ])

def get_main_menu_flex():
    """Returns the high-end Flex Message main menu."""
    logo_url = f"{WEBAPP_URL}/static/logo.png"
    
    flex_json = {
        "type": "bubble",
        "hero": {
            "type": "image",
            "url": logo_url,
            "size": "full",
            "aspectRatio": "1:1",
            "aspectMode": "cover"
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "text",
                    "text": "LawGerr AI Law Firm",
                    "weight": "bold",
                    "size": "xl",
                    "color": "#111111"
                },
                {
                    "type": "text",
                    "text": "Welcome to our Intelligent Legal Portal",
                    "size": "md",
                    "color": "#666666",
                    "margin": "md"
                }
            ]
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {
                    "type": "button",
                    "style": "primary",
                    "height": "sm",
                    "color": "#002D62",
                    "action": {
                        "type": "message",
                        "label": "💬 General Inquiry",
                        "text": "General Inquiry"
                    }
                },
                {
                    "type": "button",
                    "style": "primary",
                    "height": "sm",
                    "color": "#D4AF37",
                    "action": {
                        "type": "message",
                        "label": "⚖️ Open Case Analysis",
                        "text": "Open Case Analysis"
                    }
                }
            ]
        }
    }
    return FlexMessage(alt_text="LawGerr Main Menu", contents=FlexContainer.from_json(json.dumps(flex_json)))

def get_intake_form_flex():
    """Returns the visual Form for Case Intake."""
    logo_url = f"{WEBAPP_URL}/static/logo.png"
    
    flex_json = {
        "type": "bubble",
        "header": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {
                    "type": "text",
                    "text": "📝 Case Intake Form",
                    "weight": "bold",
                    "size": "lg",
                    "color": "#D4AF37"
                }
            ]
        },
        "hero": {
            "type": "image",
            "url": logo_url,
            "size": "full",
            "aspectRatio": "20:13",
            "aspectMode": "cover"
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "contents": [
                {
                    "type": "text",
                    "text": "Please provide the following details:",
                    "size": "sm",
                    "color": "#111111",
                    "wrap": True
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "margin": "lg",
                    "spacing": "sm",
                    "contents": [
                        {"type": "text", "text": "• Description of the event", "size": "sm", "color": "#444444"},
                        {"type": "text", "text": "• Desired legal outcome", "size": "sm", "color": "#444444"},
                        {"type": "text", "text": "• Name and contact info", "size": "sm", "color": "#444444"}
                    ]
                },
                {
                    "type": "text",
                    "text": "👇 Type your details below. Echo will open a case for you immediately.",
                    "size": "xs",
                    "color": "#888888",
                    "margin": "xl",
                    "wrap": True
                }
            ]
        }
    }
    return FlexMessage(alt_text="LawGerr Intake Form", contents=FlexContainer.from_json(json.dumps(flex_json)))

@app.post("/callback")
async def callback(request: Request):
    """Webhook endpoint for LINE Messaging API."""
    signature = request.headers.get('X-Line-Signature')
    if not signature:
        raise HTTPException(status_code=400, detail="Missing signature")

    body = await request.body()
    try:
        handler.handle(body.decode("utf-8"), signature)
    except InvalidSignatureError:
        print("[LINE] Invalid signature error")
        raise HTTPException(status_code=400, detail="Invalid signature")
    except Exception as e:
        print(f"[LINE] Error handling webhook: {e}")
        raise HTTPException(status_code=500, detail="Server error")

    return 'OK'

@handler.add(FollowEvent)
def handle_follow(event: FollowEvent):
    """Handle new followers with a greeting menu."""
    reply_token = event.reply_token
    with ApiClient(configuration) as api_client:
        line_bot_api = MessagingApi(api_client)
        line_bot_api.reply_message(
            ReplyMessageRequest(
                reply_token=reply_token,
                messages=[get_main_menu_flex()]
            )
        )

@handler.add(MessageEvent, message=TextMessageContent)
def handle_message(event: MessageEvent):
    """Handle incoming text messages from users."""
    user_id = event.source.user_id
    user_input = event.message.text
    
    if user_input.strip() == "Open Case Analysis":
        r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
        r.setex(f"lawgerr:user_state:{user_id}", 3600, "AWAITING_CASE_INTAKE")
        
        with ApiClient(configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            line_bot_api.reply_message(
                ReplyMessageRequest(
                    reply_token=event.reply_token,
                    messages=[get_intake_form_flex()]
                )
            )
        return

    loop = asyncio.get_event_loop()
    loop.create_task(process_and_reply(event.reply_token, user_id, user_input))

async def process_and_reply(reply_token, user_id, user_input):
    """Get response from Echo Core and reply to the user."""
    author_name = f"User_{user_id[:6]}"
    
    try:
        reply_text = await ask_echo(user_id, user_input, author_name, platform="line")
    except Exception as e:
        reply_text = f"Sorry, a system error occurred: {type(e).__name__}"

    if "ID: DS" in reply_text:
        import re
        case_id_match = re.search(r"ID: (DS\w+)", reply_text)
        if case_id_match:
            case_id = case_id_match.group(1)
            reply_text += f"\n\n🔗 Track status at:\n{WEBAPP_URL}/?case_id={case_id}"

    with ApiClient(configuration) as api_client:
        line_bot_api = MessagingApi(api_client)
        line_bot_api.reply_message(
            ReplyMessageRequest(
                reply_token=reply_token,
                messages=[TextMessage(text=reply_text, quick_reply=get_quick_replies())]
            )
        )

if __name__ == "__main__":
    if LINE_CHANNEL_ACCESS_TOKEN == "YOUR_LINE_ACCESS_TOKEN_HERE":
        print("CRITICAL: LINE_CHANNEL_ACCESS_TOKEN is not configured.")
        print("Please update config.py with your Messaging API token.")
    
    print(f"[Echo · LINE Relay] Starting webhook server on port {LINE_WEBHOOK_PORT}")
    uvicorn.run(app, host="0.0.0.0", port=LINE_WEBHOOK_PORT)
