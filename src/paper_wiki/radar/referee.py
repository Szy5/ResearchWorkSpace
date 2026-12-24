from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import logging
import math
from typing import Any

from paper_wiki.core.config import Settings, get_settings
from paper_wiki.discovery.jev_reranker import PAPER_TYPE_LABELS, call_jev_system_one
from paper_wiki.radar.models import RadarPaper, RadarWatchlist

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WeeklyJevVerdict:
    quality: float  # 0..1
    novelty: float  # 0..1
    must_read: float  # 0..1
    paper_type: str
    track_id: str
    confidence: float  # 0..1


def _build_weekly_questions(watchlist: RadarWatchlist) -> dict[str, Any]:
    track_criteria = {rule.id: rule.description for rule in watchlist.tracks}
    track_criteria.setdefault("other", "General AI/CS research outside the listed primary tracks")
    return {
        "quality": {
            "type": "score",
            "instructions": (
                "Assess this paper's methodological rigor, clarity, and empirical/theoretical substance "
                "for an AI/CS PhD researcher. Penalize incremental wrappers or vague claims."
            ),
            "criteria": [
                "Incremental wrapper, marketing announcement, or weak evidence",
                "Standard solid work with modest contribution",
                "Strong technical contribution with clear method and solid evaluation",
                "Landmark-grade technical insight, rigor, and compelling evidence",
            ],
        },
        "novelty": {
            "type": "score",
            "instructions": "How original is the core mechanism or paradigm compared to standard recent baselines?",
            "criteria": [
                "Routine application or minor tweak of existing methods",
                "Useful engineering improvement or combination",
                "Clear conceptual novelty or new problem formulation",
                "Paradigm-shifting idea or surprising empirical finding",
            ],
        },
        "phd_must_read": {
            "type": "noul",
            "instructions": (
                "Should this paper be highlighted in a high-signal weekly frontier digest for AI/NLP/Agent/KG PhD researchers?"
            ),
        },
        "paper_type": {
            "type": "choice",
            "instructions": "What is the primary research type of this paper?",
            "criteria": {
                "method": "Proposes a new algorithm, training method, or model architecture",
                "benchmark": "Introduces a dataset, benchmark, or evaluation protocol",
                "system": "Builds an agent framework, inference engine, or software system",
                "theory": "Focuses on theoretical analysis, scaling laws, or proofs",
                "survey": "Reviews, categorizes, or surveys existing literature",
            },
        },
        "research_track": {
            "type": "choice",
            "instructions": "Which primary research track best fits this paper?",
            "criteria": track_criteria,
        },
    }


def _build_weekly_state(paper: RadarPaper) -> str:
    signals: list[str] = []
    if paper.matched_industry_labs:
        signals.append("Industry Labs: " + ", ".join(paper.matched_industry_labs))
    if paper.matched_academic_groups:
        signals.append("Academic Groups: " + ", ".join(paper.matched_academic_groups))
    if paper.hf_upvotes > 0:
        signals.append(f"HF Daily Upvotes: {paper.hf_upvotes} (comments: {paper.hf_comments})")
    if paper.code_urls:
        signals.append("Open-source code/repo available: Yes")
    if paper.accepted_venue:
        signals.append(f"Accepted Venue: {paper.accepted_venue}")
    signal_block = "\n".join(signals) if signals else "Source: arXiv weekly submission"

    return (
        f"Title: {paper.title}\n"
        f"Categories: {', '.join(paper.categories) or paper.primary_category}\n"
        f"{signal_block}\n"
        f"Abstract: {(paper.abstract or '')[:1600]}"
    )


def evaluate_radar_paper_with_jev(
    paper: RadarPaper,
    watchlist: RadarWatchlist,
    *,
    settings: Settings,
) -> WeeklyJevVerdict:
    answers = call_jev_system_one(
        _build_weekly_state(paper),
        _build_weekly_questions(watchlist),
        settings=settings,
    )
    qual_raw = float((answers.get("quality") or {}).get("score", 0.0))
    qual_conf = float((answers.get("quality") or {}).get("confidence", 0.0))
    nov_raw = float((answers.get("novelty") or {}).get("score", 0.0))
    must_raw = float((answers.get("phd_must_read") or {}).get("noul", 0.0))
    ptype_raw = str((answers.get("paper_type") or {}).get("choice") or "method").strip().lower()
    if ptype_raw not in PAPER_TYPE_LABELS:
        ptype_raw = "method"
    track_raw = str((answers.get("research_track") or {}).get("choice") or "other").strip().lower()

    return WeeklyJevVerdict(
        quality=max(0.0, min(1.0, qual_raw / 3.0)),
        novelty=max(0.0, min(1.0, nov_raw / 3.0)),
        must_read=max(0.0, min(1.0, must_raw)),
        paper_type=PAPER_TYPE_LABELS[ptype_raw],
        track_id=track_raw,
        confidence=max(0.0, min(1.0, qual_conf)),
    )


def select_jev_candidates(
    papers: list[RadarPaper],
    *,
    max_candidates: int = 150,
    cluster_representative_ids: list[str] | None = None,
) -> list[str]:
    """Recall a high-signal candidate pool for Jev referee evaluation without scanning noise."""
    selected: list[str] = []
    seen: set[str] = set()

    def _add(arxiv_id: str) -> None:
        if arxiv_id not in seen and len(selected) < max_candidates:
            seen.add(arxiv_id)
            selected.append(arxiv_id)

    # 1. All HF Daily hits (highest upvotes first)
    for paper in sorted((p for p in papers if p.hf_upvotes > 0), key=lambda p: p.hf_upvotes, reverse=True):
        _add(paper.arxiv_id)

    # 2. All Academic PI group hits
    for paper in papers:
        if paper.matched_academic_groups:
            _add(paper.arxiv_id)

    # 3. All Industry Lab hits
    for paper in papers:
        if paper.matched_industry_labs:
            _add(paper.arxiv_id)

    # 4. Cluster representative centroid papers
    for arxiv_id in cluster_representative_ids or []:
        _add(arxiv_id)

    # 5. Open-source + accepted-venue papers to fill remaining budget
    for paper in papers:
        if paper.code_urls or paper.accepted_venue:
            _add(paper.arxiv_id)

    return selected


def compute_composite_score(paper: RadarPaper) -> float:
    """Blend Jev academic quality, HF community heat, lab authority, and open-source signals (0..10)."""
    hf_signal = min(1.0, math.log1p(max(0, paper.hf_upvotes)) / math.log1p(120))
    code_bonus = 0.08 if paper.code_urls else 0.0
    venue_bonus = 0.06 if paper.accepted_venue else 0.0
    lab_bonus = 0.08 if (paper.matched_industry_labs or paper.matched_academic_groups) else 0.0

    if paper.jev_quality is not None:
        jev_must = paper.jev_must_read if paper.jev_must_read is not None else paper.jev_quality
        jev_nov = paper.jev_novelty if paper.jev_novelty is not None else paper.jev_quality
        score = (
            paper.jev_quality * 0.42
            + jev_must * 0.25
            + jev_nov * 0.15
            + hf_signal * 0.12
            + code_bonus
            + venue_bonus
        ) * 10.0
    else:
        # Pure deterministic fallback score when Jev is skipped or unavailable
        score = (0.35 + hf_signal * 0.40 + lab_bonus + code_bonus + venue_bonus) * 10.0

    return round(min(10.0, max(0.0, score)), 3)


def evaluate_weekly_papers_with_jev(
    papers: list[RadarPaper],
    watchlist: RadarWatchlist,
    *,
    settings: Settings | None = None,
    candidate_ids: list[str] | None = None,
    enabled: bool = True,
) -> tuple[list[RadarPaper], int]:
    """Concurrently score high-signal weekly papers with TypeSafe AI Jev System-One."""
    settings = settings or get_settings()
    if not enabled or not papers or not (settings.typesafe_api_key or "").strip():
        scored = [p.model_copy(update={"composite_score": compute_composite_score(p)}) for p in papers]
        return scored, 0

    target_ids = candidate_ids if candidate_ids is not None else select_jev_candidates(
        papers, max_candidates=settings.radar_max_jev_candidates
    )
    target_set = set(target_ids[: max(1, settings.radar_max_jev_candidates)])
    to_eval = [p for p in papers if p.arxiv_id in target_set]
    if not to_eval:
        scored = [p.model_copy(update={"composite_score": compute_composite_score(p)}) for p in papers]
        return scored, 0

    track_labels = {rule.id: rule.label for rule in watchlist.tracks}
    verdicts: dict[str, WeeklyJevVerdict] = {}
    workers = max(1, min(settings.jev_max_workers, len(to_eval)))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {
            pool.submit(evaluate_radar_paper_with_jev, paper, watchlist, settings=settings): paper.arxiv_id
            for paper in to_eval
        }
        for fut in as_completed(future_map):
            arxiv_id = future_map[fut]
            try:
                verdicts[arxiv_id] = fut.result()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Jev 周度评估单篇失败（已跳过）：%s (%s)", arxiv_id, exc)

    updated: list[RadarPaper] = []
    for paper in papers:
        verdict = verdicts.get(paper.arxiv_id)
        if verdict is None:
            updated.append(paper.model_copy(update={"composite_score": compute_composite_score(paper)}))
            continue

        resolved_track = track_labels.get(verdict.track_id, paper.track)
        patched = paper.model_copy(
            update={
                "jev_quality": round(verdict.quality, 3),
                "jev_novelty": round(verdict.novelty, 3),
                "jev_must_read": round(verdict.must_read, 3),
                "jev_confidence": round(verdict.confidence, 3),
                "paper_type": verdict.paper_type,
                "jev_track": resolved_track,
                "track": resolved_track if resolved_track else paper.track,
            }
        )
        updated.append(patched.model_copy(update={"composite_score": compute_composite_score(patched)}))

    return updated, len(verdicts)
