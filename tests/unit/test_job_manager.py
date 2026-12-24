from __future__ import annotations

import gc
import logging
from pathlib import Path
import threading
import time

from paper_wiki.web.services.job_manager import JobManager


def _wait_for(predicate, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition was not met before timeout")


def test_job_progress_reflects_translated_business_logs() -> None:
    manager = JobManager()
    logger = logging.getLogger("paper_wiki.ingestion.pipeline")

    def task() -> dict[str, str]:
        logger.info("步骤 1/3：生成 summary.md")
        time.sleep(0.05)
        logger.info("Layer1 语义产物生成完成：slug=demo")
        return {"slug": "demo"}

    job = manager.submit(slug="demo", target="ingest", task=task)
    _wait_for(lambda: manager.get(job.job_id).status == "succeeded")

    final = manager.get(job.job_id)
    assert final.progress == "✅ 生成完成"
    assert final.result == {"slug": "demo"}


def test_job_progress_does_not_leak_unrelated_thread_logs() -> None:
    manager = JobManager()
    logger = logging.getLogger("paper_wiki.discovery.recommend")

    def slow_task() -> None:
        time.sleep(0.15)

    job = manager.submit(slug="_recommendations", target="recommend_refresh", task=slow_task)
    # Logged from the test thread, not the job's worker thread: must not be captured.
    logger.info("开始生成每日推荐")
    _wait_for(lambda: manager.get(job.job_id).status == "succeeded")

    assert manager.get(job.job_id).progress is None


def test_job_progress_falls_back_for_unrecognized_log_text() -> None:
    manager = JobManager()
    logger = logging.getLogger("paper_wiki.web.services.candidate_summary")

    def task() -> None:
        logger.info("some log line that isn't in the translation table")

    job = manager.submit(slug="_recommendations", target="recommend_refresh", task=task)
    _wait_for(lambda: manager.get(job.job_id).status == "succeeded")

    assert manager.get(job.job_id).progress == "⚙️ 处理中..."


def test_job_history_survives_manager_recreation(tmp_path: Path) -> None:
    storage_dir = tmp_path / ".jobs"
    manager = JobManager(storage_dir=storage_dir)
    job = manager.submit(slug="demo", target="ingest", task=lambda: {"slug": "demo"})
    _wait_for(lambda: manager.get(job.job_id).status == "succeeded")
    manager.shutdown()

    restored = JobManager(storage_dir=storage_dir)
    history = restored.list(slug="demo")

    assert [item.job_id for item in history] == [job.job_id]
    assert history[0].result == {"slug": "demo"}
    restored.shutdown()


def test_abandoned_subscribe_generator_gc_does_not_deadlock_lock() -> None:
    manager = JobManager()
    started = threading.Event()
    release = threading.Event()
    try:
        def slow_task() -> dict[str, str]:
            started.set()
            release.wait(timeout=2.0)
            return {"slug": "demo"}

        job = manager.submit(slug="demo", target="ingest", task=slow_task)
        assert started.wait(timeout=2.0)

        # Simulate an SSE client disconnecting mid-stream, leaving a suspended
        # subscribe() generator reachable only through a reference cycle.
        gen = manager.subscribe(job.job_id)
        next(gen)
        cycle: list[object] = [gen]
        cycle.append(cycle)
        del gen, cycle

        finished = threading.Event()

        def trigger_gc_under_lock() -> None:
            with manager._lock:
                gc.collect()
            finished.set()

        worker = threading.Thread(target=trigger_gc_under_lock, daemon=True)
        worker.start()
        assert finished.wait(timeout=2.0), "GC finalizing abandoned subscribe() deadlocked JobManager._lock"
        assert manager.get(job.job_id).job_id == job.job_id
        assert job.job_id not in manager._subscribers
    finally:
        release.set()
        manager.shutdown()
