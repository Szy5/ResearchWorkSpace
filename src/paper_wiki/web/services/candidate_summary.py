from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging

from paper_wiki.core.config import Settings
from paper_wiki.discovery.models import RankedCandidate, RecommendationSnapshot
from paper_wiki.discovery.recommend import write_snapshot
from paper_wiki.ingestion.llm_client import build_llm_client
from paper_wiki.ingestion.prompt_loader import load_prompt_module, resolve_prompt_path

logger = logging.getLogger(__name__)

DEFAULT_PROMPT_FILE = "candidate_summary_v1.py"


def enrich_with_display_summary(
    snapshot: RecommendationSnapshot,
    settings: Settings,
    *,
    prompt_file: str = DEFAULT_PROMPT_FILE,
    max_trending: int = 12,
) -> None:
    """Generate a concise Chinese one-line highlight for recommended & top trending candidates.

    Deduplicates by arxiv_id so papers appearing in both channels are only summarized once,
    and runs concurrently with a small worker pool for snappy refresh latency.
    """
    unique_targets: dict[str, list[RankedCandidate]] = {}
    for cand in snapshot.candidates:
        if cand.display_summary.strip():
            continue
        key = (cand.arxiv_id or cand.title).strip().lower()
        unique_targets.setdefault(key, []).append(cand)
    for cand in snapshot.trending_candidates[:max_trending]:
        if cand.display_summary.strip():
            continue
        key = (cand.arxiv_id or cand.title).strip().lower()
        unique_targets.setdefault(key, []).append(cand)

    if not unique_targets:
        return

    prompt_path = resolve_prompt_path(settings.resolved_prompts_dir(), prompt_file)
    prompt_vars = load_prompt_module(prompt_path)
    system = prompt_vars["candidate_summary_system_prompt"].strip()
    user_template = prompt_vars["candidate_summary_user_prompt"]

    llm = build_llm_client(settings)
    items = list(unique_targets.items())
    total = len(items)

    def _summarize(key: str, group: list[RankedCandidate]) -> tuple[str, str]:
        rep = group[0]
        user = user_template.replace("{PAPER_TITLE}", rep.title).replace(
            "{PAPER_ABSTRACT}", rep.abstract or "（无摘要）"
        )
        return key, llm.complete(system, user).strip()

    with ThreadPoolExecutor(max_workers=min(4, total)) as pool:
        futures = {pool.submit(_summarize, key, group): (key, group) for key, group in items}
        done_count = 0
        for fut in as_completed(futures):
            done_count += 1
            key, group = futures[fut]
            logger.info("正在为候选生成摘要 (%d/%d)", done_count, total)
            try:
                _, text = fut.result()
                for cand in group:
                    cand.display_summary = text
            except Exception as exc:  # noqa: BLE001
                logger.warning("候选摘要生成失败，回退到原始摘要：title=%s, error=%s", group[0].title, exc)

    write_snapshot(snapshot, settings)
