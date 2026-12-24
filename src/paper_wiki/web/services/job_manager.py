from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import queue
import threading
from threading import RLock
from typing import Any
import uuid

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from paper_wiki.core import progress
from paper_wiki.core.progress import JobCancelledError, StepSpec
from paper_wiki.web.services.progress_messages import FALLBACK_MESSAGE, step_for_log, translate_progress

MAX_PERSISTED_EVENTS = 300
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


class JobStep(BaseModel):
    key: str
    label: str
    status: str = "pending"
    external: str | None = None
    detail: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


class JobEvent(BaseModel):
    seq: int
    type: str
    timestamp: str
    data: dict[str, Any] = Field(default_factory=dict)


class JobRecord(BaseModel):
    job_id: str
    slug: str
    target: str
    status: str = "pending"
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None
    result: Any | None = None
    progress: str | None = None
    steps: list[JobStep] = Field(default_factory=list)
    events: list[JobEvent] = Field(default_factory=list)
    usage: dict[str, Any] | None = None


class _ProgressCaptureHandler(logging.Handler):
    """Mirrors the current job's worker-thread INFO logs into JobRecord.progress."""

    def __init__(
        self,
        thread_ident: int,
        on_message: Callable[[str], None],
        on_step: Callable[[str], None],
    ) -> None:
        super().__init__(level=logging.INFO)
        self._thread_ident = thread_ident
        self._on_message = on_message
        self._on_step = on_step

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self._thread_ident:
            return
        message = record.getMessage()
        step_key = step_for_log(message)
        if step_key:
            self._on_step(step_key)
        self._on_message(translate_progress(message))


class _JobProgressSink:
    """Writes structured step and event updates for one running job."""

    def __init__(self, manager: "JobManager", job_id: str) -> None:
        self._manager = manager
        self._job_id = job_id

    def plan(self, steps: Sequence[StepSpec]) -> None:
        self._manager._plan_steps(self._job_id, steps)

    def start(self, key: str, *, label: str | None = None, external: str | None = None) -> None:
        self._manager._start_step(self._job_id, key, label=label, external=external)

    def detail(self, text: str) -> None:
        self._manager._step_detail(self._job_id, text)

    def finish(self, key: str, *, status: str = "succeeded", detail: str | None = None) -> None:
        self._manager._finish_step(self._job_id, key, status=status, detail=detail)

    def start_if_planned(self, key: str) -> None:
        self._manager._start_step(self._job_id, key, only_if_planned=True)

    def emit_event(self, event_type: str, data: dict[str, Any] | None = None) -> None:
        self._manager._record_event(self._job_id, event_type, data or {})

    def is_cancelled(self) -> bool:
        return self._manager.is_cancelled(self._job_id)


class JobNotFoundError(Exception):
    """Raised when a job id is unknown to this process."""


class JobManager:
    """Thread-pool job queue with filesystem history, SSE pub-sub, and cooperative cancellation."""

    def __init__(self, *, max_workers: int = 2, storage_dir: Path | None = None) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="paper-wiki-job")
        self._jobs: dict[str, JobRecord] = {}
        self._seq: dict[str, int] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._subscribers: dict[str, list[queue.Queue[JobEvent | None]]] = {}
        self._lock = RLock()
        self._storage_dir = storage_dir
        if self._storage_dir is not None:
            self._storage_dir.mkdir(parents=True, exist_ok=True)
            self._load_history()
        package_logger = logging.getLogger("paper_wiki")
        if package_logger.getEffectiveLevel() > logging.INFO:
            package_logger.setLevel(logging.INFO)

    def submit(
        self,
        *,
        slug: str,
        target: str,
        task: Callable[[], Any],
        steps: Sequence[StepSpec] | None = None,
    ) -> JobRecord:
        now = self._now()
        job = JobRecord(
            job_id=uuid.uuid4().hex,
            slug=slug,
            target=target,
            created_at=now,
            steps=[JobStep(key=spec.key, label=spec.label, external=spec.external) for spec in steps or []],
            events=[
                JobEvent(
                    seq=1,
                    type="job.created",
                    timestamp=now,
                    data={"slug": slug, "target": target, "status": "pending"},
                )
            ],
        )
        with self._lock:
            self._jobs[job.job_id] = job
            self._seq[job.job_id] = 1
            self._cancel_events[job.job_id] = threading.Event()
            self._persist_locked(job)
        self._executor.submit(self._run, job.job_id, task)
        return self.get(job.job_id)

    def get(self, job_id: str) -> JobRecord:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise JobNotFoundError(f"unknown job id: {job_id}")
        return job.model_copy(deep=True)

    def events(self, job_id: str, *, after_seq: int = 0) -> list[JobEvent]:
        job = self.get(job_id)
        return [event for event in job.events if event.seq > after_seq]

    def is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancel_events.get(job_id)
            return bool(ev and ev.is_set())

    def cancel(self, job_id: str) -> JobRecord:
        """Request cooperative cancellation of a pending or running job."""
        now = self._now()
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise JobNotFoundError(f"unknown job id: {job_id}")
            if job.status in TERMINAL_STATUSES:
                return job.model_copy(deep=True)
            cancel_ev = self._cancel_events.setdefault(job_id, threading.Event())
            cancel_ev.set()
            if job.status == "pending":
                steps = [item.model_copy() for item in job.steps]
                for item in steps:
                    if item.status in {"pending", "running"}:
                        item.status = "cancelled"
                        item.finished_at = now
                event = self._next_event_locked(job_id, "job.cancelled", {"status": "cancelled", "reason": "任务已取消"})
                updated_events = self._append_event_locked(job.events, event)
                self._replace_locked(
                    job,
                    status="cancelled",
                    finished_at=now,
                    progress="任务已取消",
                    error="任务已手动停止。",
                    steps=steps,
                    events=updated_events,
                )
                self._fanout_locked(job_id, event, close=True)
            else:
                event = self._next_event_locked(job_id, "job.cancel_requested", {"status": "running"})
                updated_events = self._append_event_locked(job.events, event)
                self._replace_locked(job, progress="正在停止任务…", events=updated_events)
                self._fanout_locked(job_id, event)
            return self._jobs[job_id].model_copy(deep=True)

    def subscribe(self, job_id: str, *, after_seq: int = 0, heartbeat_seconds: float = 15.0) -> Iterator[JobEvent | None]:
        """Yield historical events after ``after_seq`` and then live events until job finishes.

        Yields ``None`` periodically as a keepalive sentinel for SSE comments.
        """
        subscriber: queue.Queue[JobEvent | None] = queue.Queue()
        registered = False
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise JobNotFoundError(f"unknown job id: {job_id}")
            raw_replay = [event for event in job.events if event.seq > after_seq]
            is_terminal = job.status in TERMINAL_STATUSES
            if not is_terminal:
                self._subscribers.setdefault(job_id, []).append(subscriber)
                registered = True
        replay = [event.model_copy(deep=True) for event in raw_replay]

        last_seq = after_seq
        try:
            for event in replay:
                last_seq = max(last_seq, event.seq)
                yield event
            if is_terminal:
                return
            while True:
                try:
                    item = subscriber.get(timeout=heartbeat_seconds)
                except queue.Empty:
                    with self._lock:
                        current = self._jobs.get(job_id)
                        if current is None or current.status in TERMINAL_STATUSES:
                            return
                    yield None
                    continue
                if item is None:
                    return
                if item.seq > last_seq:
                    last_seq = item.seq
                    yield item
        finally:
            if registered:
                with self._lock:
                    subs = self._subscribers.get(job_id)
                    if subs and subscriber in subs:
                        subs.remove(subscriber)
                        if not subs:
                            self._subscribers.pop(job_id, None)

    def list(
        self,
        *,
        slug: str | None = None,
        target: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[JobRecord]:
        with self._lock:
            jobs = list(self._jobs.values())
        if slug is not None:
            jobs = [job for job in jobs if job.slug == slug]
        if target is not None:
            jobs = [job for job in jobs if job.target == target]
        if status is not None:
            jobs = [job for job in jobs if job.status == status]
        jobs.sort(key=lambda job: job.created_at, reverse=True)
        return [job.model_copy(deep=True) for job in jobs[: max(1, min(limit, 500))]]

    def shutdown(self) -> None:
        with self._lock:
            for subs in self._subscribers.values():
                for sub in subs:
                    sub.put_nowait(None)
            self._subscribers.clear()
        self._executor.shutdown(wait=False, cancel_futures=False)

    def _run(self, job_id: str, task: Callable[[], Any]) -> None:
        if self.is_cancelled(job_id):
            return
        self._update(job_id, status="running", started_at=self._now())
        self._record_event(job_id, "job.running", {"status": "running"})
        sink = _JobProgressSink(self, job_id)
        handler = _ProgressCaptureHandler(
            threading.get_ident(),
            on_message=lambda text: self._log_progress(job_id, text),
            on_step=sink.start_if_planned,
        )
        root_logger = logging.getLogger("paper_wiki")
        root_logger.addHandler(handler)
        token = progress.install_sink(sink)
        try:
            try:
                result = task()
                if self.is_cancelled(job_id):
                    raise JobCancelledError("任务已手动停止。")
            except JobCancelledError as exc:
                reason = str(exc) or "任务已手动停止。"
                self._close_steps(job_id, status="cancelled", error=reason)
                self._finalize(job_id, status="cancelled", error=reason, progress_text="任务已停止")
                return
            except Exception as exc:  # pragma: no cover - exercised through API polling.
                self._close_steps(job_id, status="failed", error=str(exc))
                self._finalize(job_id, status="failed", error=str(exc))
                return
        finally:
            progress.reset_sink(token)
            root_logger.removeHandler(handler)
        self._close_steps(job_id, status="succeeded")
        self._finalize(job_id, status="succeeded", result=jsonable_encoder(result))

    def _finalize(
        self,
        job_id: str,
        *,
        status: str,
        result: Any | None = None,
        error: str | None = None,
        progress_text: str | None = None,
    ) -> None:
        now = self._now()
        with self._lock:
            job = self._jobs[job_id]
            event_type = f"job.{status}"
            event_data: dict[str, Any] = {"status": status}
            if error:
                event_data["error"] = error
            if result is not None:
                event_data["result"] = result
            if job.usage is not None:
                event_data["usage"] = job.usage
            event = self._next_event_locked(job_id, event_type, event_data)
            events = self._append_event_locked(job.events, event)
            updates: dict[str, Any] = {
                "status": status,
                "finished_at": now,
                "events": events,
            }
            if result is not None:
                updates["result"] = result
            if error is not None:
                updates["error"] = error
            if progress_text is not None:
                updates["progress"] = progress_text
            self._replace_locked(job, **updates)
            self._fanout_locked(job_id, event, close=True)

    def _record_event(self, job_id: str, event_type: str, data: dict[str, Any]) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            event = self._next_event_locked(job_id, event_type, jsonable_encoder(data))
            # Token deltas are streamed live to SSE subscribers without bloating persisted JSON.
            if event_type == "agent.message_delta":
                self._fanout_locked(job_id, event)
                return
            changes: dict[str, Any] = {"events": self._append_event_locked(job.events, event)}
            if event_type == "agent.usage":
                changes["usage"] = event.data
            elif event_type == "agent.tool_use":
                name = str(event.data.get("name", ""))
                args = event.data.get("arguments") or {}
                target_hint = args.get("path") or args.get("pattern") or args.get("scope") or ""
                if name:
                    changes["progress"] = f"正在调用 {name}{f'（{target_hint}）' if target_hint else ''}"
            self._replace_locked(job, **changes)
            self._fanout_locked(job_id, event)

    def _log_progress(self, job_id: str, text: str) -> None:
        with self._lock:
            job = self._jobs[job_id]
            if text == FALLBACK_MESSAGE and any(item.status == "running" for item in job.steps):
                return
            if job.progress == text:
                return
            event = self._next_event_locked(job_id, "job.progress", {"message": text})
            events = self._append_event_locked(job.events, event)
            self._replace_locked(job, progress=text, events=events)
            self._fanout_locked(job_id, event)

    def _plan_steps(self, job_id: str, specs: Sequence[StepSpec]) -> None:
        with self._lock:
            job = self._jobs[job_id]
            known = {item.key for item in job.steps}
            steps = [item.model_copy() for item in job.steps]
            steps.extend(
                JobStep(key=spec.key, label=spec.label, external=spec.external)
                for spec in specs
                if spec.key not in known
            )
            self._replace_locked(job, steps=steps)

    def _start_step(
        self,
        job_id: str,
        key: str,
        *,
        label: str | None = None,
        external: str | None = None,
        only_if_planned: bool = False,
    ) -> None:
        now = self._now()
        with self._lock:
            job = self._jobs[job_id]
            steps = [item.model_copy() for item in job.steps]
            target = next((item for item in steps if item.key == key), None)
            if target is None:
                if only_if_planned:
                    return
                target = JobStep(key=key, label=label or key, external=external)
                steps.append(target)
            if target.status == "running":
                return
            for item in steps:
                if item.status == "running" and item.key != key:
                    item.status = "succeeded"
                    item.finished_at = now
            target.status = "running"
            target.started_at = now
            target.finished_at = None
            target.detail = None
            if label:
                target.label = label
            if external:
                target.external = external
            event = self._next_event_locked(
                job_id,
                "step.started",
                {"key": target.key, "label": target.label, "external": target.external},
            )
            events = self._append_event_locked(job.events, event)
            self._replace_locked(job, steps=steps, progress=target.label, events=events)
            self._fanout_locked(job_id, event)

    def _step_detail(self, job_id: str, text: str) -> None:
        with self._lock:
            job = self._jobs[job_id]
            steps = [item.model_copy() for item in job.steps]
            running = next((item for item in steps if item.status == "running"), None)
            if running is None:
                return
            running.detail = text
            event = self._next_event_locked(job_id, "step.detail", {"key": running.key, "detail": text})
            events = self._append_event_locked(job.events, event)
            self._replace_locked(job, steps=steps, events=events)
            self._fanout_locked(job_id, event)

    def _finish_step(self, job_id: str, key: str, *, status: str, detail: str | None) -> None:
        with self._lock:
            job = self._jobs[job_id]
            steps = [item.model_copy() for item in job.steps]
            target = next((item for item in steps if item.key == key), None)
            if target is None:
                return
            target.status = status
            target.finished_at = self._now()
            if detail is not None:
                target.detail = detail
            event = self._next_event_locked(
                job_id,
                "step.finished",
                {"key": target.key, "label": target.label, "status": status, "detail": detail},
            )
            events = self._append_event_locked(job.events, event)
            self._replace_locked(job, steps=steps, events=events)
            self._fanout_locked(job_id, event)

    def _close_steps(self, job_id: str, *, status: str, error: str | None = None) -> None:
        now = self._now()
        with self._lock:
            job = self._jobs[job_id]
            steps = [item.model_copy() for item in job.steps]
            for item in steps:
                if item.status == "running":
                    item.status = status
                    item.finished_at = now
                    if status in {"failed", "cancelled"} and error and not item.detail:
                        item.detail = error
                elif item.status == "pending":
                    if status == "succeeded":
                        item.status = "skipped"
                    elif status == "cancelled":
                        item.status = "cancelled"
                        item.finished_at = now
            self._replace_locked(job, steps=steps)

    def _next_event_locked(self, job_id: str, event_type: str, data: dict[str, Any]) -> JobEvent:
        seq = self._seq.get(job_id, 0) + 1
        self._seq[job_id] = seq
        return JobEvent(seq=seq, type=event_type, timestamp=self._now(), data=data)

    def _append_event_locked(self, events: list[JobEvent], event: JobEvent) -> list[JobEvent]:
        updated = [*events, event]
        if len(updated) > MAX_PERSISTED_EVENTS:
            return updated[-MAX_PERSISTED_EVENTS:]
        return updated

    def _fanout_locked(self, job_id: str, event: JobEvent, *, close: bool = False) -> None:
        subs = self._subscribers.get(job_id)
        if not subs:
            return
        for sub in list(subs):
            sub.put_nowait(event)
            if close:
                sub.put_nowait(None)

    def _replace_locked(self, job: JobRecord, **changes: Any) -> None:
        updated = job.model_copy(update=changes)
        self._jobs[job.job_id] = updated
        self._persist_locked(updated)

    def _update(self, job_id: str, **changes: Any) -> None:
        with self._lock:
            self._replace_locked(self._jobs[job_id], **changes)

    def _load_history(self) -> None:
        assert self._storage_dir is not None
        for path in sorted(self._storage_dir.glob("*.json")):
            try:
                job = JobRecord.model_validate_json(path.read_text(encoding="utf-8"))
            except Exception as exc:
                logging.getLogger(__name__).warning("跳过不可读取的任务记录：%s, error=%s", path, exc)
                continue
            if job.status in {"pending", "running"}:
                job = job.model_copy(
                    update={
                        "status": "failed",
                        "finished_at": self._now(),
                        "error": "服务进程在任务完成前退出，请重新提交任务。",
                    }
                )
                self._persist_locked(job)
            self._jobs[job.job_id] = job
            self._seq[job.job_id] = max((ev.seq for ev in job.events), default=0)

    def _persist_locked(self, job: JobRecord) -> None:
        if self._storage_dir is None:
            return
        path = self._storage_dir / f"{job.job_id}.json"
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(job.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(path)

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()
