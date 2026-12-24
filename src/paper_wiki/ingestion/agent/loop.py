"""Minimal OpenAI-compatible Agent Loop with LangSmith tracing, SSE events, and cancellation."""

from __future__ import annotations

from collections.abc import Callable
import json
import logging
import ssl
import time
from typing import Any

import httpx
from langsmith import traceable
from openai import APIConnectionError, APITimeoutError, OpenAI
from pydantic import BaseModel, Field

from paper_wiki.core import progress
from paper_wiki.core.config import Settings, get_settings
from paper_wiki.ingestion.agent.sandbox import PaperSandbox, TOOL_SCHEMAS
from paper_wiki.ingestion.agent.tracing import current_trace_id, langsmith_trace_scope, maybe_wrap_openai

logger = logging.getLogger(__name__)

EventCallback = Callable[[str, dict[str, Any]], None]
CancelCheck = Callable[[], bool]


class AgentUsage(BaseModel):
    """Aggregated token and call counts across one Agent Loop run."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    llm_calls: int = 0
    tool_calls: int = 0


class ToolCallRecord(BaseModel):
    """Lightweight audit record of one tool execution inside the loop."""

    step: int
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    output_chars: int = 0


class AgentRunResult(BaseModel):
    """Final output and observability metadata from one Agent Loop execution."""

    content: str
    steps: int
    usage: AgentUsage = Field(default_factory=AgentUsage)
    trace_id: str | None = None
    tool_history: list[ToolCallRecord] = Field(default_factory=list)


@traceable(run_type="tool", name="paper_sandbox_tool")
def _execute_sandbox_tool(sandbox: PaperSandbox, name: str, arguments: dict[str, Any]) -> str:
    """Execute one read-only sandbox tool inside a dedicated LangSmith tool span."""
    return sandbox.dispatch(name, arguments)


def _extract_cached_tokens(usage: Any) -> int:
    """Extract cached prompt tokens across OpenAI/Gemini and DeepSeek response shapes."""
    if usage is None:
        return 0
    direct = getattr(usage, "prompt_cache_hit_tokens", None)
    if isinstance(direct, int):
        return direct
    details = getattr(usage, "prompt_tokens_details", None)
    if details is not None:
        cached = getattr(details, "cached_tokens", None)
        if isinstance(cached, int):
            return cached
        if isinstance(details, dict) and isinstance(details.get("cached_tokens"), int):
            return details["cached_tokens"]
    if isinstance(usage, dict):
        if isinstance(usage.get("prompt_cache_hit_tokens"), int):
            return usage["prompt_cache_hit_tokens"]
        nested = usage.get("prompt_tokens_details") or {}
        if isinstance(nested.get("cached_tokens"), int):
            return nested["cached_tokens"]
    return 0


def _extract_cache_write_tokens(usage: Any) -> int:
    """Extract Anthropic/proxy cache creation tokens when available."""
    if usage is None:
        return 0
    details = getattr(usage, "prompt_tokens_details", None)
    if details is not None:
        for attr in ("cache_write_tokens", "cached_creation_tokens", "cache_creation_input_tokens"):
            val = getattr(details, attr, None)
            if isinstance(val, int):
                return val
            if isinstance(details, dict) and isinstance(details.get(attr), int):
                return details[attr]
    for attr in ("cache_creation_input_tokens", "claude_cache_creation_5_m_tokens"):
        val = getattr(usage, attr, None)
        if isinstance(val, int):
            return val
    return 0


def _accumulate_usage(target: AgentUsage, usage: Any) -> None:
    target.llm_calls += 1
    if usage is None:
        return
    prompt = getattr(usage, "prompt_tokens", None) or 0
    completion = getattr(usage, "completion_tokens", None) or 0
    total = getattr(usage, "total_tokens", None) or (prompt + completion)
    target.prompt_tokens += int(prompt)
    target.completion_tokens += int(completion)
    target.total_tokens += int(total)
    target.cached_tokens += _extract_cached_tokens(usage)
    target.cache_write_tokens += _extract_cache_write_tokens(usage)


def _consume_completion(
    response_or_stream: Any,
    *,
    on_text_delta: Callable[[str], None] | None = None,
    should_cancel: CancelCheck | None = None,
) -> tuple[str, list[dict[str, Any]], Any, str | None]:
    """Normalize both non-streaming ChatCompletion and SSE chunk streams into (content, tool_calls, usage, finish_reason)."""
    if hasattr(response_or_stream, "choices"):
        choice = response_or_stream.choices[0]
        message = choice.message
        finish_reason = getattr(choice, "finish_reason", None)
        content = getattr(message, "content", None) or ""
        raw_tcs = getattr(message, "tool_calls", None) or []
        tool_calls = [
            {
                "id": tc.id,
                "type": getattr(tc, "type", "function") or "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments or "{}",
                },
            }
            for tc in raw_tcs
        ]
        if content and not tool_calls and on_text_delta is not None:
            on_text_delta(content)
        return content, tool_calls, getattr(response_or_stream, "usage", None), finish_reason

    content_parts: list[str] = []
    tc_map: dict[int, dict[str, Any]] = {}
    final_usage: Any = None
    finish_reason: str | None = None
    for chunk in response_or_stream:
        if should_cancel is not None and should_cancel():
            close_fn = getattr(response_or_stream, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass
            raise progress.JobCancelledError("任务已手动停止。")
        chunk_usage = getattr(chunk, "usage", None)
        if chunk_usage is not None:
            final_usage = chunk_usage
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue
        if getattr(choices[0], "finish_reason", None):
            finish_reason = choices[0].finish_reason
        delta = getattr(choices[0], "delta", None)
        if delta is None:
            continue
        delta_content = getattr(delta, "content", None)
        if delta_content:
            content_parts.append(delta_content)
            if not tc_map and on_text_delta is not None:
                on_text_delta(delta_content)
        for delta_tc in getattr(delta, "tool_calls", None) or []:
            idx = getattr(delta_tc, "index", 0)
            entry = tc_map.setdefault(
                idx,
                {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
            )
            if getattr(delta_tc, "id", None):
                entry["id"] = delta_tc.id
            if getattr(delta_tc, "type", None):
                entry["type"] = delta_tc.type
            fn = getattr(delta_tc, "function", None)
            if fn is not None:
                if getattr(fn, "name", None):
                    entry["function"]["name"] += fn.name
                if getattr(fn, "arguments", None):
                    entry["function"]["arguments"] += fn.arguments

    ordered_tcs = [tc_map[idx] for idx in sorted(tc_map)]
    return "".join(content_parts), ordered_tcs, final_usage, finish_reason


def _build_assistant_message(content: str, tool_calls: list[dict[str, Any]]) -> dict[str, Any]:
    """Keep only standard OpenAI assistant fields for maximum proxy compatibility."""
    payload: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        payload["tool_calls"] = tool_calls
    return payload


def _build_openai_client(settings: Settings) -> OpenAI:
    if not settings.api_key:
        raise ValueError("Missing API_KEY/OPENAI_API_KEY in environment")
    timeout = httpx.Timeout(
        connect=settings.llm_connect_timeout_seconds,
        read=settings.request_timeout_seconds,
        write=settings.request_timeout_seconds,
        pool=settings.llm_connect_timeout_seconds,
    )
    http_client_kwargs: dict[str, Any] = {"timeout": timeout}
    if settings.llm_http_proxy:
        http_client_kwargs["proxy"] = settings.llm_http_proxy
        http_client_kwargs["trust_env"] = False
    else:
        http_client_kwargs["trust_env"] = True

    kwargs: dict[str, Any] = {
        "api_key": settings.api_key,
        "http_client": httpx.Client(**http_client_kwargs),
        "max_retries": 1,
    }
    if settings.base_url:
        kwargs["base_url"] = settings.base_url
    return OpenAI(**kwargs)


def _preview_tool_output(text: str, limit: int = 420) -> str:
    clipped = text.strip()
    if len(clipped) <= limit:
        return clipped
    return clipped[:limit].rstrip() + "…"


class PaperAgentLoop:
    """Append-only tool-calling loop for exploring a single paper folder."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client: Any | None = None,
        max_steps: int | None = None,
        stream: bool | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.max_steps = max(2, max_steps or self.settings.agent_max_steps)
        raw_client = client if client is not None else _build_openai_client(self.settings)
        # Default to SSE streaming for real OpenAI clients to avoid 60s reverse-proxy 504 timeouts.
        self._use_streaming = stream if stream is not None else isinstance(raw_client, OpenAI)
        self.client = maybe_wrap_openai(raw_client, self.settings)

    def run(
        self,
        *,
        slug: str,
        system_prompt: str,
        initial_user_prompt: str,
        sandbox: Any,
        history: list[dict[str, str]] | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        model_override: str | None = None,
        on_event: EventCallback | None = None,
        should_cancel: CancelCheck | None = None,
        final_step_instruction: str | None = None,
        tool_schemas: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> AgentRunResult:
        """Run the agent loop inside a LangSmith tracing scope and return result + stats."""
        active_model = (model_override or "").strip() or self.settings.model_name
        run_tags = ["paper-wiki", "paper-agent", active_model, *(tags or [])]
        run_metadata = {
            "slug": slug,
            "model": active_model,
            "max_steps": self.max_steps,
            **(metadata or {}),
        }
        with langsmith_trace_scope(self.settings, tags=run_tags, metadata=run_metadata):
            return self._run_traced(
                slug=slug,
                system_prompt=system_prompt,
                initial_user_prompt=initial_user_prompt,
                sandbox=sandbox,
                history=history,
                model_name=active_model,
                on_event=on_event,
                should_cancel=should_cancel,
                final_step_instruction=final_step_instruction,
                tool_schemas=tool_schemas,
                max_tokens=max_tokens,
            )

    @traceable(run_type="chain", name="paper_reader_agent")
    def _run_traced(
        self,
        *,
        slug: str,
        system_prompt: str,
        initial_user_prompt: str,
        sandbox: Any,
        history: list[dict[str, str]] | None = None,
        model_name: str | None = None,
        on_event: EventCallback | None = None,
        should_cancel: CancelCheck | None = None,
        final_step_instruction: str | None = None,
        tool_schemas: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> AgentRunResult:
        active_model = model_name or self.settings.model_name
        cancel_fn = should_cancel or progress.is_cancelled

        def emit(event_type: str, **payload: Any) -> None:
            if on_event is not None:
                on_event(event_type, payload)
            else:
                progress.emit_event(event_type, **payload)

        def ensure_not_cancelled() -> None:
            if cancel_fn():
                raise progress.JobCancelledError("任务已手动停止。")

        # Append-only messages preserve prefix prompt caching across loop iterations.
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
        ]
        for turn in history or []:
            role = turn.get("role")
            content = (turn.get("content") or "").strip()
            if role in {"user", "assistant"} and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": initial_user_prompt})

        usage = AgentUsage()
        tool_history: list[ToolCallRecord] = []
        stitched_parts: list[str] = []
        continuations = 0
        last_step_nudge = (
            final_step_instruction
            or "你已达到最大检索步数，请立即基于已读取的材料直接输出最终完整的中文精读 Markdown（不要再调用工具）。"
        )

        for step in range(1, self.max_steps + 1):
            ensure_not_cancelled()
            is_last_step = step == self.max_steps
            is_continuing = bool(stitched_parts)
            if is_last_step and messages[-1]["role"] == "tool":
                messages.append({"role": "user", "content": last_step_nudge})

            request_kwargs: dict[str, Any] = {
                "model": active_model,
                "messages": messages,
                "temperature": 0.1,
            }
            if max_tokens is not None and max_tokens > 0:
                request_kwargs["max_tokens"] = max_tokens
            if self._use_streaming:
                request_kwargs["stream"] = True
                request_kwargs["stream_options"] = {"include_usage": True}
            if not is_last_step and not is_continuing:
                request_kwargs["tools"] = tool_schemas if tool_schemas is not None else TOOL_SCHEMAS
                request_kwargs["tool_choice"] = "auto"

            logger.info("Agent Loop 第 %d/%d 步：slug=%s, model=%s", step, self.max_steps, slug, active_model)
            emit("agent.step_started", step=step, max_steps=self.max_steps, model=active_model)
            emit("agent.thinking", step=step)

            max_attempts = 3
            content_raw = ""
            tool_calls: list[dict[str, Any]] = []
            step_usage: Any = None
            finish_reason: str | None = None
            for attempt in range(1, max_attempts + 1):
                ensure_not_cancelled()
                try:
                    response = self.client.chat.completions.create(**request_kwargs)
                    content_raw, tool_calls, step_usage, finish_reason = _consume_completion(
                        response,
                        on_text_delta=lambda delta: emit("agent.message_delta", step=step, delta=delta),
                        should_cancel=cancel_fn,
                    )
                    # Some OpenAI-compatible proxies occasionally return HTTP 200 with
                    # empty content and no tool_calls (e.g. completion_tokens=1). Retry.
                    if not content_raw.strip() and not tool_calls:
                        if attempt >= max_attempts:
                            break
                        wait_s = min(4.0, 1.5 * attempt)
                        logger.warning(
                            "Agent Loop 第 %d 步收到空响应（attempt %d/%d），%.1fs 后重试",
                            step,
                            attempt,
                            max_attempts,
                            wait_s,
                        )
                        emit(
                            "job.progress",
                            message=f"第 {step} 步模型空响应，正在自动重试（{attempt}/{max_attempts - 1}）…",
                        )
                        time.sleep(wait_s)
                        continue
                    break
                except (APIConnectionError, APITimeoutError, httpx.TransportError, ssl.SSLError) as exc:
                    if attempt >= max_attempts:
                        raise
                    wait_s = min(4.0, 1.5 * attempt)
                    logger.warning(
                        "Agent Loop 第 %d 步流式连接抖动（attempt %d/%d），%.1fs 后重试：%s",
                        step,
                        attempt,
                        max_attempts,
                        wait_s,
                        exc,
                    )
                    emit(
                        "job.progress",
                        message=f"第 {step} 步连接抖动，正在自动重试（{attempt}/{max_attempts - 1}）…",
                    )
                    time.sleep(wait_s)

            _accumulate_usage(usage, step_usage)
            emit("agent.usage", **usage.model_dump())
            messages.append(_build_assistant_message(content_raw, tool_calls))

            if not tool_calls or is_last_step:
                if (
                    finish_reason == "length"
                    and not tool_calls
                    and not is_last_step
                    and continuations < 2
                    and content_raw.strip()
                ):
                    stitched_parts.append(content_raw)
                    continuations += 1
                    logger.warning(
                        "Agent Loop 第 %d 步输出达到长度上限（finish_reason=length），自动触发第 %d 次无缝续写",
                        step,
                        continuations,
                    )
                    messages.append(
                        {
                            "role": "user",
                            "content": "你的输出在上一句因长度上限中断。请紧接中断处的最后一个字符无缝续写剩余内容，不要重复任何已输出内容，直到全文完整收尾。",
                        }
                    )
                    continue

                if stitched_parts:
                    stitched_parts.append(content_raw)
                    content = "".join(stitched_parts).strip()
                else:
                    content = content_raw.strip()
                if not content:
                    raise ValueError(f"Agent returned empty final content on step {step} for slug={slug}")
                trace_id = current_trace_id()
                emit("agent.message", step=step, text=content)
                logger.info(
                    "Agent Loop 完成：slug=%s, steps=%d, tool_calls=%d, prompt_tokens=%d, cached_tokens=%d, cache_write_tokens=%d, completion_tokens=%d, trace_id=%s",
                    slug,
                    step,
                    usage.tool_calls,
                    usage.prompt_tokens,
                    usage.cached_tokens,
                    usage.cache_write_tokens,
                    usage.completion_tokens,
                    trace_id,
                )
                return AgentRunResult(
                    content=content,
                    steps=step,
                    usage=usage,
                    trace_id=trace_id,
                    tool_history=tool_history,
                )

            for tc in tool_calls:
                ensure_not_cancelled()
                tool_name = tc["function"]["name"]
                tool_call_id = tc.get("id") or f"call-{step}-{usage.tool_calls + 1}"
                raw_args = tc["function"]["arguments"] or "{}"
                try:
                    parsed_args = json.loads(raw_args)
                    if not isinstance(parsed_args, dict):
                        raise ValueError("Tool arguments must be a JSON object.")
                except (json.JSONDecodeError, ValueError) as exc:
                    tool_output = f"Error: Invalid JSON arguments for {tool_name}: {exc}"
                    parsed_args = {}
                    emit(
                        "agent.tool_use",
                        step=step,
                        tool_call_id=tool_call_id,
                        name=tool_name,
                        arguments=parsed_args,
                    )
                else:
                    emit(
                        "agent.tool_use",
                        step=step,
                        tool_call_id=tool_call_id,
                        name=tool_name,
                        arguments=parsed_args,
                    )
                    tool_output = _execute_sandbox_tool(sandbox, tool_name, parsed_args)

                usage.tool_calls += 1
                is_error = tool_output.startswith("Error:")
                emit(
                    "agent.tool_result",
                    step=step,
                    tool_call_id=tool_call_id,
                    name=tool_name,
                    output_chars=len(tool_output),
                    preview=_preview_tool_output(tool_output),
                    is_error=is_error,
                )
                tool_history.append(
                    ToolCallRecord(
                        step=step,
                        name=tool_name,
                        arguments=parsed_args,
                        output_chars=len(tool_output),
                    )
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": tool_output,
                    }
                )

        raise RuntimeError(f"Agent Loop exited unexpectedly without output for slug={slug}")
