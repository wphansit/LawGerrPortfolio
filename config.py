import os
from dotenv import load_dotenv

# Load environment variables from .env file for local development
load_dotenv()

# Infrastructure config for the LawGerr Multi-Agent Framework
# Note: Hostnames have been generalized for global deployment

LMSTUDIO_BASE_URL = os.getenv("LMSTUDIO_BASE_URL", "http://llm-server:1235/v1")
LMSTUDIO_MODEL_LLM = "gemma-4-e2b-it"       # Fast model for agent workers
LMSTUDIO_MODEL_LLM_HEAVY = "gemma-4-e2b-it" 
LMSTUDIO_MODEL_CHAT = "gemma-4-e2b-it"      
LMSTUDIO_MINI_URL = os.getenv("LMSTUDIO_MINI_URL", "http://llm-server:1235/v1")
LMSTUDIO_MODEL_EMBED = "text-embedding-mxbai-embed-large-v1" 

CHROMADB_HOST = os.getenv("CHROMADB_HOST", "infra-node")
CHROMADB_PORT = 8000

REDIS_HOST = os.getenv("REDIS_HOST", "infra-node")
REDIS_PORT = 6379

# RAG Gateway URL
RAG_SERVER_URL = os.getenv("RAG_SERVER_URL", "http://infra-node:8001")

SSH_HOSTS = {
    "llm-server": "llm-server",
    "infra-node": "infra-node",
}

# Messaging API Credentials
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
LINE_CHANNEL_SECRET = os.getenv("LINE_CHANNEL_SECRET")
LINE_CHANNEL_ACCESS_TOKEN = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")

# Web Application Settings
WEBAPP_URL = os.getenv("WEBAPP_URL", "https://your-firm-portal.com")
LINE_WEBHOOK_PORT = 7862