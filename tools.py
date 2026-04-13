import os
import json
import uuid
import time
import requests
import redis
from datetime import datetime
from duckduckgo_search import DDGS
import chromadb
from config import (
    REDIS_HOST, REDIS_PORT, RAG_SERVER_URL, CHROMADB_HOST, CHROMADB_PORT,
    LMSTUDIO_MINI_URL, LMSTUDIO_MODEL_CHAT
)
from openai import OpenAI

# -- Redis Connection ----------------------------------------------------------
def get_redis():
    return redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)

# -- Tool Definitions ----------------------------------------------------------
TOOL_DEFINITIONS = [
    {
        "name": "query_rag_server",
        "description": "Query the Supreme Court (Deka) RAG database via the FastAPI gateway.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Legal question or search terms."},
                "top_k": {"type": "integer", "description": "Number of results to return.", "default": 5}
            },
            "required": ["query"]
        }
    },
    {
        "name": "query_chroma",
        "description": "Search inside the internal ChromaDB vector database (Deka precedents).",
        "parameters": {
            "type": "object",
            "properties": {
                "collection_name": {"type": "string", "description": "Name of the collection (usually 'deka').", "default": "deka"},
                "query": {"type": "string", "description": "Semantic search query."},
                "n_results": {"type": "integer", "description": "Number of matches to return.", "default": 5}
            },
            "required": ["query"]
        }
    },
    {
        "name": "list_chroma_collections",
        "description": "List all available collections in the internal ChromaDB database.",
        "parameters": {"type": "object", "properties": {}}
    },
    {
        "name": "web_search",
        "description": "Search the live web for current information, news, or general data using DuckDuckGo.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query."},
                "max_results": {"type": "integer", "description": "Limit results.", "default": 5}
            },
            "required": ["query"]
        }
    },
    {
        "name": "redis_push_intake",
        "description": "Bridge a customer inquiry directly into the LawGerr intake pipeline.",
        "parameters": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "Full text of the legal problem."},
                "source": {"type": "string", "description": "The origin (e.g., 'discord:username')."},
                "lawyer_advice": {"type": "string", "description": "Any prior advice if mentioned.", "default": "N/A"}
            },
            "required": ["question", "source"]
        }
    },
    {
        "name": "redis_get_job",
        "description": "Get the current status and notes for an existing LawGerr case by ID.",
        "parameters": {
            "type": "object",
            "properties": {
                "case_id": {"type": "string", "description": "The Case ID to check (e.g. DS240412ABCD)."}
            },
            "required": ["case_id"]
        }
    },
    {
        "name": "write_note",
        "description": "Save content to a markdown file for persistence or reporting.",
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "The name of the file (should end in .md)."},
                "content": {"type": "string", "description": "The markdown content to save."}
            },
            "required": ["filename", "content"]
        }
    },
    {
        "name": "read_note",
        "description": "Read content from a markdown file.",
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "The name of the file to read."}
            },
            "required": ["filename"]
        }
    },
    {
        "name": "delegate_to_researcher",
        "description": "Delegate a research task to Iris (Researcher Agent).",
        "parameters": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Specific research instructions."},
                "parent_job_id": {"type": "string", "description": "The ID of the calling job."}
            },
            "required": ["task"]
        }
    },
    {
        "name": "delegate_to_lex_legal",
        "description": "Delegate a legal audit task to Lex (Senior Legal Agent).",
        "parameters": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Legal analysis or audit task."},
                "parent_job_id": {"type": "string", "description": "The ID of the calling job."}
            },
            "required": ["task"]
        }
    },
    {
        "name": "delegate_to_ops_monitor",
        "description": "Delegate an infrastructure health check to Argus (Ops Monitor).",
        "parameters": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Status check instructions."},
                "parent_job_id": {"type": "string", "description": "The ID of the calling job."}
            },
            "required": ["task"]
        }
    },
    {
        "name": "redis_update_job",
        "description": "Update the status and progress of a LawGerr loop job.",
        "parameters": {
            "type": "object",
            "properties": {
                "case_id": {"type": "string"},
                "status": {"type": "string", "enum": ["queued", "processing", "completed", "error", "blocked"]},
                "note": {"type": "string", "description": "Short update message."}
            },
            "required": ["case_id", "status"]
        }
    },
    {
        "name": "report_to_felix_hr",
        "description": "As HR Lead, send a high-priority policy directive or audit feedback to the Managing Director.",
        "parameters": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "The HR instruction or audit feedback."},
                "severity": {"type": "string", "enum": ["info", "warning", "critical"], "default": "info"}
            },
            "required": ["message"]
        }
    },
    {
        "name": "check_hr_directives",
        "description": "As Managing Director, check for any pending HR instructions or policy updates.",
        "parameters": {"type": "object", "properties": {}}
    },
]

def get_openai_tools(tools_list):
    """Filter TOOL_DEFINITIONS and format for OpenAI function calling."""
    return [{"type": "function", "function": t} for t in tools_list]

# -- Implementation of Tool Functions ------------------------------------------

def query_rag_server(query, top_k=5):
    try:
        resp = requests.post(f"{RAG_SERVER_URL}/query", json={"question": query, "top_k": top_k}, timeout=30)
        if resp.status_code == 200:
            return json.dumps(resp.json(), ensure_ascii=False)
        return f"Error: {resp.status_code} - {resp.text}"
    except Exception as e:
        return f"Exception querying RAG server: {e}"

def write_note(filename, content):
    try:
        with open(filename, "w", encoding="utf-8") as f:
            f.write(content)
        import re
        m = re.search(r"lawgerr_official_analysis_(.+)\.md$", filename)
        if m:
            case_id = m.group(1)
            try:
                r = get_redis()
                r.set(f"lawgerr:report:{case_id}", content)
                r.expire(f"lawgerr:report:{case_id}", 86400 * 30)  # 30 days TTL
            except Exception:
                pass
        return f"Successfully wrote to {filename}"
    except Exception as e:
        return f"Error writing note: {e}"

def read_note(filename):
    try:
        if not os.path.exists(filename):
            return f"Error: File {filename} not found."
        with open(filename, "r", encoding="utf-8") as f:
            return f.read()
    except Exception as e:
        return f"Error reading note: {e}"

def _delegate_task(queue_name, task, parent_job_id=None):
    r = get_redis()
    subtask_id = f"sub_{uuid.uuid4().hex[:8]}"
    payload = {
        "subtask_id": subtask_id,
        "task": task,
        "parent_job_id": parent_job_id,
        "created_at": datetime.now().isoformat()
    }
    r.rpush(queue_name, json.dumps(payload, ensure_ascii=False))
    
    result_key = f"lawgerr:result:{subtask_id}"
    print(f"  [Tools] Waiting for result on {result_key}...", flush=True)
    item = r.blpop(result_key, timeout=300)
    if item:
        return item[1]
    return f"Timeout waiting for response from {queue_name}"

def delegate_to_researcher(task, parent_job_id=None):
    return _delegate_task("lawgerr:queue:researcher", task, parent_job_id)

def delegate_to_lex_legal(task, parent_job_id=None):
    return _delegate_task("lawgerr:queue:lex_legal", task, parent_job_id)

def delegate_to_ops_monitor(task, parent_job_id=None):
    return _delegate_task("lawgerr:queue:ops_monitor", task, parent_job_id)

def redis_update_job(case_id, status, note=""):
    try:
        r = get_redis()
        key = f"lawgerr:job:{case_id}"
        r.hset(key, mapping={
            "status": status,
            "updated_at": datetime.now().isoformat(),
            "note": note
        })
        return f"Job {case_id} updated to {status}"
    except Exception as e:
        return f"Error updating Redis: {e}"

def validate_legal_relevance(question):
    """Call a mini LLM to decide if a question is about Law/Legality."""
    try:
        client = OpenAI(base_url=LMSTUDIO_MINI_URL, api_key="lm-studio", timeout=10)
        prompt = (
            "You are a Legal Triage Officer. Decide if the following user input is a "
            "request for legal advice, a law-related question, or a legal case facts description.\n\n"
            "If it is a legal question, respond with ONLY: [LEGAL]\n"
            "If it is a riddle, a joke, a general knowledge question, or nonsense, "
            "respond with ONLY: [REJECTED]\n\n"
            f"User input: {question}"
        )
        resp = client.chat.completions.create(
            model=LMSTUDIO_MODEL_CHAT,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=10,
            temperature=0
        )
        verdict = resp.choices[0].message.content.strip()
        return verdict == "[LEGAL]"
    except Exception as e:
        print(f"Triage error: {e}")
        return True

def redis_push_intake(question, source, lawyer_advice="N/A"):
    if not validate_legal_relevance(question):
        return (
            "REJECTION: Your inquiry does not appear to be legally relevant. "
            "LawGerr provides analysis specifically for legal disputes and cases. "
            "Please provide more specific details if you have a legal concern."
        )

    try:
        r = get_redis()
        case_id = f"DS{datetime.now().strftime('%y%m%d')}{uuid.uuid4().hex[:4].upper()}"
        payload = {
            "case_id": case_id,
            "question": question,
            "source_url": source,
            "lawyer_advice": lawyer_advice,
            "submitted_at": datetime.now().isoformat()
        }
        r.lpush("lawgerr:queue:intake", json.dumps(payload, ensure_ascii=False))
        r.hset(f"lawgerr:job:{case_id}", mapping={
            "case_id": case_id,
            "status": "queued",
            "submitted_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "note": "Case pushed to LawGerr Loop (SOP Verified).",
            "question": question[:400]
        })
        return f"SUCCESS: Case created with ID: {case_id}. The analysis will take 5-15 minutes."
    except Exception as e:
        return f"Error pushing to Redis: {e}"

def redis_get_job(case_id):
    try:
        r = get_redis()
        data = r.hgetall(f"lawgerr:job:{case_id}")
        if not data:
            return f"No record found for Case ID: {case_id}"
        return json.dumps(data, ensure_ascii=False)
    except Exception as e:
        return f"Error getting job status: {e}"

def web_search(query, max_results=5):
    try:
        results = []
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                results.append(f"Title: {r['title']}\nSource: {r['href']}\nBody: {r['body']}")
        return "\n\n---\n\n".join(results) or "No web results found."
    except Exception as e:
        return f"Web search failed: {e}"

def query_chroma(query, collection_name="deka", n_results=5):
    try:
        client = chromadb.HttpClient(host=CHROMADB_HOST, port=CHROMADB_PORT)
        collection = client.get_collection(name=collection_name)
        results = collection.query(query_texts=[query], n_results=n_results)
        
        formatted = []
        for i, text in enumerate(results['documents'][0]):
            meta = results['metadatas'][0][i] if results['metadatas'] else {}
            dist = results['distances'][0][i] if results['distances'] else 0
            formatted.append(f"[Result {i+1}] (Distance: {dist:.4f})\n{text}\nMetadata: {meta}")
        
        return "\n\n---\n\n".join(formatted) or "No matches found in ChromaDB."
    except Exception as e:
        return f"ChromaDB query failed: {e}"

def list_chroma_collections():
    try:
        client = chromadb.HttpClient(host=CHROMADB_HOST, port=CHROMADB_PORT)
        cols = client.list_collections()
        return ", ".join([c.name for c in cols])
    except Exception as e:
        return f"Failed to list collections: {e}"

def dispatch_tool(name, args):
    if name == "query_rag_server":
        return query_rag_server(**args)
    if name == "write_note":
        return write_note(**args)
    if name == "read_note":
        return read_note(**args)
    if name == "delegate_to_researcher":
        return delegate_to_researcher(**args)
    if name == "delegate_to_lex_legal":
        return delegate_to_lex_legal(**args)
    if name == "delegate_to_ops_monitor":
        return delegate_to_ops_monitor(**args)
    if name == "redis_update_job":
        return redis_update_job(**args)
    if name == "redis_push_intake":
        return redis_push_intake(**args)
    if name == "redis_get_job":
        return redis_get_job(**args)
    if name == "web_search":
        return web_search(**args)
    if name == "query_chroma":
        return query_chroma(**args)
    if name == "list_chroma_collections":
        return list_chroma_collections()
    if name == "report_to_felix_hr":
        return report_to_felix_hr(**args)
    if name == "check_hr_directives":
        return check_hr_directives()
    return f"Tool {name} not implemented in dispatcher."

def report_to_felix_hr(message, severity="info"):
    try:
        r = get_redis()
        payload = {
            "message": message,
            "severity": severity,
            "timestamp": datetime.now().isoformat()
        }
        r.lpush("lawgerr:directives:hr", json.dumps(payload, ensure_ascii=False))
        return "HR Directive successfully queued for Felix."
    except Exception as e:
        return f"Error reporting to HR queue: {e}"

def check_hr_directives():
    try:
        r = get_redis()
        directives = []
        while True:
            d = r.rpop("lawgerr:directives:hr")
            if not d:
                break
            directives.append(d)
        if not directives:
            return "No pending HR directives."
        return "\n---\n".join(directives)
    except Exception as e:
        return f"Error checking HR directives: {e}"
