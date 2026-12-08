# Backend API & Streaming Contract

This reference documents the endpoints and JSON payloads consumed by the React frontend.

## Endpoints

- `GET /health` -> `{"status": "ok"}`
- `GET /config/status` -> `{provider, model, mock_mode, key_configured, max_code_chars}`
- `POST /llm/test` -> `{ok, provider, model, mock_mode, reply}`
- `POST /tools/analyze` -> `{findings, metrics, chunks_count}` (static analysis only)
- `POST /review` -> `ReviewResult` + `trace` (`list[AgentEvent]`)
- `POST /review/stream` -> Server-Sent Events (`text/event-stream`)
- `GET /samples` -> list of `{id, display_name, filename, language, mode, description}`
- `GET /samples/{id}` -> sample metadata + `content`
- `GET /reviews?limit=&offset=&q=&degraded=&language=&since=` -> paginated `ReviewListResponse` (`total`, `limit`, `offset`, `items` without `result_json`/`trace_json`)
- `GET /reviews/{id}` -> full `ReviewDetailRecord` (`result`, `trace`, `code` if stored, `stored_code`)
- `DELETE /reviews/{id}` -> `{deleted: 1}` (404 if unknown, 400 on invalid UUID)
- `DELETE /reviews?confirm=true` -> `{deleted: N}` (400 if `confirm=true` is omitted)
- `GET /settings/history` -> `{store_code: bool}`
- `PUT /settings/history` -> `{store_code: bool}`

## Review History Privacy

- When `store_code` is `true` (default), finished reviews store `code`, `result`, and `trace` in SQLite (`REVIEW_DB_PATH`, default `backend/data/reviews.db`).
- When `store_code` is `false`, `code` is stored as `NULL`, `stored_code` is `false`, and `fixed_code` is stripped from all stored findings and trace events. API keys and request headers are never stored.

## Parallelism & CLI Reporting

- `SPECIALIST_CONCURRENCY` (`1–4`, default `2`) and `SPECIALIST_STAGGER_SECONDS` (default `0.5`) control bounded specialist execution; `SPECIALIST_CONCURRENCY=1` preserves sequential event order.
- `backend/app/reports.py` provides `to_markdown(result, filename)` and `to_sarif(result, filename)` (SARIF 2.1.0), used by `python -m codereview review`.

## SSE Stream (`POST /review/stream`)

Each message uses:

```text
event: <event_type>
data: <json>
```

Event types emitted during a review:
`started`, `tool_call`, `tool_result`, `thinking`, `plan`, `agent_start`, `finding`, `verify`, `agent_done`, `warning`, `done`, `error`, and a final `result` event whose `data` is the full `ReviewResult`. Heartbeat comments (`: ping`) are sent every 10 seconds if the stream is idle.

## Key Fields on `ReviewResult`

- `findings`: list of `Finding` objects sorted by severity then `line_start`
- `summary`: concise 2–3 sentence summary (prefixed with `"Partial review: ..."` when `degraded` is `true`)
- `counts_by_severity`: map of severity -> count
- `counts_by_category`: map of category -> count
- `llm_calls_used`: logical LLM calls consumed (excluding transient retries)
- `tools_called`: tool names executed during the review
- `duration_ms`: total review runtime in milliseconds
- `warnings`: human-readable warnings emitted during the review (including transient retries, fallback model usage, and budget/timeout notices)
- `degraded`: `true` if the planner, any specialist, or the verifier LLM failed or was skipped
- `failed_agents`: list of failed/incomplete agent names (e.g. `["security", "performance", "style"]`)

## `Finding.source` Values

- `"ruff"` — reported by Ruff
- `"bandit"` — reported by Bandit
- `"eslint"` — reported by ESLint (JavaScript / TypeScript)
- `"semgrep"` — reported by Semgrep (when `SEMGREP_ENABLED=true`)
- `"llm"` — reported by an LLM specialist
- `"ruff+bandit"`, `"ruff+llm"`, `"bandit+llm"`, `"ruff+bandit+llm"`, `"eslint+llm"`, `"semgrep+llm"`, `"eslint+semgrep"`, `"eslint+semgrep+llm"` — merged finding corroborated by multiple sources

## Dev-Only Failure Simulation (`MOCK_FAIL_AGENTS`)

For testing degraded reviews and retry warnings offline, set `MOCK_FAIL_AGENTS` in `backend/.env` (for example `MOCK_FAIL_AGENTS=security,style`). This setting is honored **only** when `LLM_PROVIDER=mock` (or when running in mock mode) and simulates HTTP 503 failures for the listed agents.
