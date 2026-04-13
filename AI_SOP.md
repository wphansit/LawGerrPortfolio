# LawGerr: Standard Operating Procedure (AI SOP v1.2)

## §1. The "Search-First" Protocol
1.  **Mandatory RAG Search**: No agent shall provide a legal opinion or analysis without first querying the `deka` knowledge base.
2.  **Citation Requirement**: All analysis must include specific Deka numbers (e.g. Deka 123/2560) or explicitly state no match was found.
3.  **Failure Mode**: If RAG search fails technically, agents must document the error code and attempt a secondary search via `web_search` before proceeding.

## §2. Multi-Agent Communication & Auditability
1.  **Redis-Only Communication**: All delegation between agents (e.g., Felix to Iris) must occur via the Redis server using the `delegate_to_*` tools.
2.  **No Direct Overrides**: Agents must not bypass the intended sequence (LawGerr Loop) through internal reasoning.
3.  **HR Directives (Hana - Felix)**: The Managing Director (Felix) must check the `lawgerr:directives:hr` queue in Redis at the start of every case cycle to receive instructions or policy updates from Hana.

## §3. FLAG Standard for Reporting
1.  **Facts**: Clear deconstruction of the legal situation.
2.  **Law/Intent**: Analysis of specific intent (Section 59) and applicable statutes.
3.  **Analysis**: Application of Deka precedents to the facts.
4.  **Guidance**: Actionable legal advice grounded in evidence.

## §4. Internal Auditing
1.  **QA Signature**: Every "Official Report" must be audited by Hana or VERA and carry a **Compliance Signature**.
2.  **Non-Compliance Flagging**: Reports lacking RAG evidence or citations must be marked as `[NON-COMPLIANT]`.

## §5. Case Triage & Rejection Criteria (New in v1.2)
1.  **Legal Relevance Gate**: All intake questions must be validated for legal relevance at the entry point (Echo/Relay). 
2.  **Rejection Standard**: Purely logical puzzles (riddles), non-legal advice (cooking, general tech support), or abusive content must be rejected immediately.
3.  **The Rejection Path**: If a case is rejected, the loop is terminated. A polite response is generated stating that the firm only handles legal matters. No further agents (Iris/Lex) should be loaded.
4.  **Audit Trail**: All rejected intakes must be logged for HR review to ensure accuracy of the triage logic.

---
**Authorized by:** Felix (MD), Hana (Senior HR), Axel (Engineer)
**Date:** 2026-04-13
**Version:** 1.2 — Triage Enforcement
