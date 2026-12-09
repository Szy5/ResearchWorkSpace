"""Structured step progress, event streaming, and cancellation for long-running tasks.

Domain code (publishing, ingestion, single-paper QA) reports coarse steps and
fine-grained events through the module-level helpers here. When code runs inside
a web background job, JobManager installs a sink for the current thread and the
steps/events show up in the job record and SSE stream; anywhere else (CLI,
tests) the helpers are silent no-ops.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Protocol


class JobCancelledError(Exception):
    """Raised cooperatively when a running background job is interrupted."""


@dataclass(frozen=True)
class StepSpec:
    key: str
    label: str
    external: str | None = None


class ProgressSink(Protocol):
    def plan(self, steps: Sequence[StepSpec]) -> None: ...

    def start(self, key: str, *, label: str | None = None, external: str | None = None) -> None: ...

    def detail(self, text: str) -> None: ...

    def finish(self, key: str, *, status: str = "succeeded", detail: str | None = None) -> None: ...

    def emit_event(self, event_type: str, data: dict[str, Any] | None = None) -> None: ...

    def is_cancelled(self) -> bool: ...


_current_sink: ContextVar[ProgressSink | None] = ContextVar("paper_wiki_progress_sink", default=None)


def install_sink(sink: ProgressSink | None) -> object:
    return _current_sink.set(sink)


def reset_sink(token: object) -> None:
    _current_sink.reset(token)  # type: ignore[arg-type]


def plan(steps: Sequence[StepSpec]) -> None:
    sink = _current_sink.get()
    if sink is not None:
        sink.plan(steps)


def detail(text: str) -> None:
    sink = _current_sink.get()
    if sink is not None:
        sink.detail(text)


def skip(key: str, reason: str | None = None) -> None:
    sink = _current_sink.get()
    if sink is not None:
        sink.finish(key, status="skipped", detail=reason)


def emit_event(event_type: str, **data: Any) -> None:
    """Emit a fine-grained structured event to the active job sink, if any."""
    sink = _current_sink.get()
    if sink is not None and hasattr(sink, "emit_event"):
        sink.emit_event(event_type, data)


def is_cancelled() -> bool:
    """Return True when the active job has been requested to stop."""
    sink = _current_sink.get()
    if sink is not None and hasattr(sink, "is_cancelled"):
        return bool(sink.is_cancelled())
    return False


def check_cancelled(message: str = "任务已手动停止。") -> None:
    """Cooperatively abort execution when the active job was cancelled."""
    if is_cancelled():
        raise JobCancelledError(message)


@contextmanager
def step(key: str, label: str | None = None, *, external: str | None = None) -> Iterator[None]:
    sink = _current_sink.get()
    if sink is None:
        yield
        return
    check_cancelled()
    sink.start(key, label=label, external=external)
    try:
        yield
    except JobCancelledError as exc:
        sink.finish(key, status="cancelled", detail=str(exc) or "已取消")
        raise
    except BaseException as exc:
        sink.finish(key, status="failed", detail=str(exc) or type(exc).__name__)
        raise
    sink.finish(key)
