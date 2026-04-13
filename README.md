# LawGerr: Scalable Multi-Agent Legal Reasoning Framework

LawGerr is an autonomous, decentralized AI legal firm designed to process complex legal inquiries using a chain of specialized agents. It integrates retrieval-augmented generation (RAG) with a strict compliance framework (SOP) to deliver high-quality, cited legal analysis.

## 🏛 Architecture: The LawGerr Loop

The system operates on an asynchronous "LawGerr Loop" orchestrated via **Redis**. Agents communicate through task delegation rather than direct coupling.

```mermaid
graph TD
    User((User)) -->|LINE/Discord| Echo[Echo: Front-line Triage]
    Echo -->|Push Intake| Redis[(Redis Queue)]
    Redis -->|Orchestrate| Felix[Felix: Managing Director]
    Felix -->|Delegate Research| Iris[Iris: Legal Researcher]
    Iris -->|Query| ChromaDB[(Deka RAG Database)]
    ChromaDB -->|Retrieve Precedents| Iris
    Iris -->|Research Note| Felix
    Felix -->|Delegate Drafting| Lex[Lex: Legal Drafter]
    Lex -->|Official Report| Felix
    Felix -->|QA Audit| Hana[Hana: Senior HR/Compliance]
    Hana -->|Verified Report| User
```

## 🚀 Key Features

-   **Multi-Agent Orchestration**: Specialized agents for Triage (Echo), Management (Felix), Research (Iris), and Drafting (Lex).
-   **RAG-Powered Legal Accuracy**: Connected to a custom ChromaDB collection containing Thai Supreme Court precedents (Deka).
-   **Strict SOP Compliance**: All outputs must follow the **FLAG** standard (Facts, Law, Analysis, Guidance) as defined in our [AI SOP](AI_SOP.md).
-   **Multi-Channel Integration**: Live bridge to Discord and LINE Messaging API via dedicated relays.
-   **Asynchronous Scaling**: Built on a Redis-based task queue, allowing agents to run on separate machines (Distributed Architecture).

## 🛠 Tech Stack

-   **Framework**: FastAPI (Web Engine), Python 3.10+
-   **Communication**: Redis (Task Queue), WebSockets (Monitor Relay)
-   **Database**: ChromaDB (Vector Database for RAG)
-   **AI Engine**: LLM (hosted via LM Studio), Sentence Transformers (Embeddings)
-   **Infrastructure**: Tailscale (Secure Inter-node Connectivity)

## 📄 Reporting Standard (FLAG)

The system ensures all legal analysis follows a professional structure:
-   **Facts**: Deconstruction of the situation.
-   **Law/Intent**: Analysis of applicable statutes and legal intent.
-   **Analysis**: Application of Supreme Court precedents to the facts.
-   **Guidance**: Actionable legal outcomes.

*See our [Legal Analysis Template](docs/legal_analysis_template.md) for more details.*

## ⚙️ Setup & Configuration

1.  Clone the repository:
    ```bash
    git clone https://github.com/yourusername/LawGerrPortfolio.git
    ```
2.  Install dependencies:
    ```bash
    pip install -r requirements.txt
    ```
3.  Configure your environment in `.env` (refer to `.env.example`).
4.  Run the system monitor:
    ```bash
    python monitor.py
    ```

---
**Disclaimer**: *This project is a technical demonstration of AI orchestration and legal reasoning systems. It does not constitute actual legal advice.*
