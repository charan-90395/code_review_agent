import asyncio
import contextlib
import json
import logging
import threading
from typing import Any, AsyncIterator

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from app.agent import AgentEvent, make_event, run_review, run_review_with_trace
from app.config import Settings, get_settings
from app.llm import LLMError, get_llm_client
from app.review_guard import ReviewBusyError, review_guard
from app.samples_catalog import get_sample, list_samples
from app.schemas import (
    ConfigStatusResponse,
    DeleteReviewResponse,
    Finding,
    HistorySettings,
    LLMTestRequest,
    LLMTestResponse,
    ReviewApiResponse,
    ReviewDetailRecord,
    ReviewListResponse,
    ReviewRequest,
    SampleDetail,
    SampleSummary,
    ToolsAnalyzeResponse,
)
from app.storage import (
    delete_all_reviews,
    delete_review,
    get_history_settings,
    get_review,
    list_reviews,
    save_review,
    update_history_settings,
)
from app.tools import (
    chunk_code,
    get_code_metrics,
    parse_code_or_diff,
    run_bandit,
    run_ruff,
)

logger = logging.getLogger(__name__)

HEARTBEAT_INTERVAL_SECONDS = 10.0

settings = get_settings()

app = FastAPI(title=settings.app_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin, "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health_check() -> dict[str, str]:
    """Return service health status."""
    return {"status": "ok"}


@app.get("/config/status", response_model=ConfigStatusResponse)
def config_status() -> ConfigStatusResponse:
    """Return safe runtime LLM configuration status without exposing any secrets."""
    cfg = get_settings()
    return ConfigStatusResponse(
        provider=cfg.effective_provider,
        model="mock-reviewer-v1" if cfg.mock_mode else cfg.gemini_model,
        mock_mode=cfg.mock_mode,
        key_configured=cfg.key_configured,
        max_code_chars=cfg.max_code_chars,
    )


@app.post("/llm/test", response_model=LLMTestResponse)
def test_llm(payload: LLMTestRequest | None = Body(default=None)) -> LLMTestResponse:
    """Send a tiny test prompt through the active LLM client."""
    cfg = get_settings()
    request_data = payload or LLMTestRequest()
    try:
        client = get_llm_client(cfg)
        reply = client.generate_text(
            system="You are a helpful code review assistant.",
            prompt=request_data.prompt,
        )
    except LLMError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    return LLMTestResponse(
        ok=True,
        provider=client.provider_name,
        model=client.model_name,
        mock_mode=cfg.mock_mode,
        reply=reply,
    )


def _deduplicate_syntax_findings(findings: list[Finding]) -> list[Finding]:
    seen_syntax: set[tuple[int | None, str]] = set()
    deduped: list[Finding] = []
    for item in findings:
        if item.title.startswith("SyntaxError:"):
            key = (item.line_start, item.title)
            if key in seen_syntax:
                continue
            seen_syntax.add(key)
        deduped.append(item)
    return deduped


@app.post("/tools/analyze", response_model=ToolsAnalyzeResponse)
def analyze_with_tools(request: ReviewRequest) -> ToolsAnalyzeResponse:
    """Run deterministic static tools (ruff, bandit, chunker, metrics) with no LLM calls."""
    if request.mode == "diff":
        parsed = parse_code_or_diff(
            request.code,
            mode="diff",
            filename=request.filename,
        )
        rebuilt_files = parsed.get("rebuilt_files", [])
        findings: list[Finding] = []
        total_chunks = 0
        combined_code_parts: list[str] = []

        for file_data in rebuilt_files:
            file_code = file_data.get("code", "")
            file_name = file_data.get("filename") or request.filename or "snippet.py"
            if not file_code.strip():
                continue
            combined_code_parts.append(file_code)
            findings.extend(
                run_ruff(file_code, filename=file_name, language=request.language)
            )
            findings.extend(
                run_bandit(file_code, filename=file_name, language=request.language)
            )
            total_chunks += len(
                chunk_code(file_code, language=request.language or "python")
            )

        combined_code = "\n".join(combined_code_parts)
        metrics = get_code_metrics(
            combined_code,
            language=request.language or "python",
        )
        return ToolsAnalyzeResponse(
            findings=_deduplicate_syntax_findings(findings),
            metrics=metrics,
            chunks_count=total_chunks,
        )

    filename = request.filename or "snippet.py"
    findings = run_ruff(request.code, filename=filename, language=request.language)
    findings.extend(
        run_bandit(request.code, filename=filename, language=request.language)
    )
    chunks = chunk_code(request.code, language=request.language or "python")
    metrics = get_code_metrics(request.code, language=request.language or "python")

    return ToolsAnalyzeResponse(
        findings=_deduplicate_syntax_findings(findings),
        metrics=metrics,
        chunks_count=len(chunks),
    )


def _validate_review_request(request: ReviewRequest, cfg: Settings) -> None:
    if not request.code.strip():
        raise HTTPException(status_code=400, detail="Code input cannot be empty.")
    if len(request.code) > cfg.max_code_chars:
        raise HTTPException(
            status_code=413,
            detail=(
                f"Input exceeds MAX_CODE_CHARS limit "
                f"({len(request.code)} > {cfg.max_code_chars} characters)."
            ),
        )


def _format_sse(event_name: str, payload_json: str) -> str:
    return f"event: {event_name}\ndata: {payload_json}\n\n"


@app.post("/review", response_model=ReviewApiResponse)
def review_code(request: ReviewRequest) -> ReviewApiResponse:
    """Run the full multi-agent code review pipeline and return result plus event trace."""
    cfg = get_settings()
    _validate_review_request(request, cfg)

    try:
        review_guard.acquire(cfg.review_cooldown_seconds)
    except ReviewBusyError as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc

    try:
        result, trace = run_review_with_trace(request, settings=cfg)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    finally:
        review_guard.release()

    try:
        save_review(
            request=request,
            result=result,
            trace=trace,
            model="mock-reviewer-v1" if cfg.mock_mode else cfg.gemini_model,
            provider=cfg.effective_provider,
        )
    except Exception as exc:
        logger.warning("Failed to save review history: %s", exc)

    return ReviewApiResponse(**result.model_dump(), trace=trace)


@app.post("/review/stream")
async def review_code_stream(
    request: ReviewRequest,
    raw_request: Request,
) -> StreamingResponse:
    """Stream live AgentEvent updates over Server-Sent Events followed by the final 'result' event."""
    cfg = get_settings()
    _validate_review_request(request, cfg)

    try:
        review_guard.acquire(cfg.review_cooldown_seconds)
    except ReviewBusyError as exc:
        raise HTTPException(status_code=429, detail=exc.message) from exc

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    cancel_event = threading.Event()

    def _safe_enqueue(item: tuple[str, Any]) -> None:
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(queue.put_nowait, item)

    def _worker() -> None:
        try:
            for event in run_review(
                request,
                settings=cfg,
                cancel_event=cancel_event,
                live_event_sink=lambda evt: _safe_enqueue(("event", evt)),
            ):
                if cancel_event.is_set():
                    break
                _safe_enqueue(("event", event))
        except Exception as exc:
            _safe_enqueue(("error", f"Review pipeline failed: {exc}"))
        finally:
            review_guard.release()
            _safe_enqueue(("eof", None))

    worker_thread = threading.Thread(target=_worker, daemon=True)
    worker_thread.start()

    async def event_generator() -> AsyncIterator[str]:
        collected_trace: list[AgentEvent] = []
        try:
            while True:
                if await raw_request.is_disconnected():
                    cancel_event.set()
                    break

                try:
                    kind, payload = await asyncio.wait_for(
                        queue.get(),
                        timeout=HEARTBEAT_INTERVAL_SECONDS,
                    )
                except asyncio.TimeoutError:
                    if await raw_request.is_disconnected():
                        cancel_event.set()
                        break
                    yield ": ping\n\n"
                    continue

                if kind == "eof":
                    break

                if kind == "error":
                    err_evt: AgentEvent = make_event("error", "orchestrator", str(payload))
                    yield _format_sse("error", err_evt.model_dump_json())
                    break

                evt: AgentEvent = payload
                collected_trace.append(evt)
                yield _format_sse(evt.type, evt.model_dump_json())

                if evt.type == "done" and evt.data is not None:
                    try:
                        save_review(
                            request=request,
                            result=evt.data,
                            trace=collected_trace,
                            model="mock-reviewer-v1" if cfg.mock_mode else cfg.gemini_model,
                            provider=cfg.effective_provider,
                        )
                    except Exception as exc:
                        logger.warning("Failed to save streamed review history: %s", exc)
                        warn_evt = make_event(
                            "warning",
                            "storage",
                            "Could not save review history",
                        )
                        yield _format_sse("warning", warn_evt.model_dump_json())
                    yield _format_sse("result", json.dumps(evt.data))
        finally:
            cancel_event.set()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/samples", response_model=list[SampleSummary])
def get_samples() -> list[SampleSummary]:
    """List available demo code/diff samples."""
    return list_samples()


@app.get("/samples/{sample_id:path}", response_model=SampleDetail)
def get_sample_by_id(sample_id: str) -> SampleDetail:
    """Return metadata and content for a single demo sample."""
    try:
        return get_sample(sample_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/reviews", response_model=ReviewListResponse)
def get_reviews(
    limit: int = 20,
    offset: int = 0,
    q: str | None = None,
    degraded: bool | None = None,
    language: str | None = None,
    since: str | None = None,
) -> ReviewListResponse:
    """List saved reviews (newest first, paginated, without large result/trace payloads)."""
    return list_reviews(
        limit=limit,
        offset=offset,
        q=q,
        degraded=degraded,
        language=language,
        since=since,
    )


@app.get("/reviews/{review_id}", response_model=ReviewDetailRecord)
def get_review_by_id(review_id: str) -> ReviewDetailRecord:
    """Return full saved review record by UUID."""
    try:
        record = get_review(review_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail="Review not found.")
    return record


@app.delete("/reviews/{review_id}", response_model=DeleteReviewResponse)
def delete_review_by_id(review_id: str) -> DeleteReviewResponse:
    """Delete a single saved review by UUID."""
    try:
        deleted = delete_review(review_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Review not found.")
    return DeleteReviewResponse(deleted=1)


@app.delete("/reviews", response_model=DeleteReviewResponse)
def clear_reviews(confirm: bool = Query(default=False)) -> DeleteReviewResponse:
    """Delete all saved reviews (requires confirm=true)."""
    if not confirm:
        raise HTTPException(
            status_code=400,
            detail="Query parameter confirm=true is required to delete all reviews.",
        )
    return delete_all_reviews()


@app.get("/settings/history", response_model=HistorySettings)
def read_history_settings() -> HistorySettings:
    """Return current review history privacy settings."""
    return get_history_settings()


@app.put("/settings/history", response_model=HistorySettings)
def save_history_settings(payload: HistorySettings) -> HistorySettings:
    """Update review history privacy settings."""
    return update_history_settings(payload.store_code)
