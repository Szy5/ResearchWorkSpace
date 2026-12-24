from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import logging
import math
from typing import Any

import requests

from paper_wiki.core.config import Settings
from paper_wiki.discovery.models import RankedCandidate, SearchCandidate

logger = logging.getLogger(__name__)

PAPER_TYPE_LABELS: dict[str, str] = {
    "method": "Method",
    "benchmark": "Benchmark",
    "system": "System",
    "theory": "Theory",
    "survey": "Survey",
}


@dataclass(frozen=True)
class JevEvalResult:
    relevance: float  # 0..1
    quality: float  # 0..1
    must_read: float  # 0..1
    paper_type: str  # method | benchmark | system | theory | survey
    confidence: float  # 0..1


def _build_questions() -> dict[str, Any]:
    return {
        "relevance": {
            "type": "score",
            "instructions": "How relevant is this candidate paper to the researcher's profile, interests, and positive examples (and unlike their dismissed examples)?",
            "criteria": [
                "Not relevant or matches dismissed/excluded topics",
                "Slightly related broad AI/CS background",
                "Closely relevant to the researcher's active areas",
                "Direct hit on the researcher's core research focus",
            ],
        },
        "quality": {
            "type": "score",
            "instructions": "Based on the title and abstract, how strong are the methodological originality and empirical/theoretical rigor?",
            "criteria": [
                "Incremental wrapper, vague claims, or weak contribution",
                "Solid standard work with moderate novelty",
                "Strong contribution with clear technical insight and evaluation",
                "Breakthrough or landmark-level technical idea and evidence",
            ],
        },
        "paper_type": {
            "type": "choice",
            "instructions": "What is the primary category of this research paper?",
            "criteria": {
                "method": "Proposes a new algorithm, training method, or model architecture",
                "benchmark": "Introduces a dataset, benchmark, or evaluation protocol",
                "system": "Builds an agent framework, inference engine, or software system",
                "theory": "Focuses on theoretical analysis, scaling laws, or proofs",
                "survey": "Reviews, categorizes, or surveys existing literature",
            },
        },
        "must_read": {
            "type": "noul",
            "instructions": "Should this paper be flagged as a high-priority must-read for this researcher today?",
        },
    }


def _build_state(
    candidate: SearchCandidate,
    *,
    research_profile: str,
    positive_titles: list[str],
    negative_titles: list[str],
) -> str:
    parts: list[str] = []
    if research_profile.strip():
        parts.append(f"Researcher Profile:\n{research_profile.strip()[:900]}")
    if positive_titles:
        parts.append("Liked / Recent Library Papers:\n" + "\n".join(f"- {t}" for t in positive_titles[:8]))
    if negative_titles:
        parts.append("Dismissed / Disliked Papers:\n" + "\n".join(f"- {t}" for t in negative_titles[:6]))
    community = f"HF Daily Upvotes: {candidate.upvotes}" if candidate.upvotes else "Source: arXiv daily"
    parts.append(
        f"Candidate Paper:\nTitle: {candidate.title}\n{community}\nAbstract: {(candidate.abstract or '')[:1500]}"
    )
    return "\n\n".join(parts)


def call_jev_system_one(
    state: str,
    questions: dict[str, Any],
    *,
    settings: Settings,
) -> dict[str, Any]:
    """Send a structured System-One evaluation request to TypeSafe AI Jev."""
    api_key = (settings.typesafe_api_key or "").strip()
    if not api_key:
        raise ValueError("TYPESAFE_API_KEY is not configured")

    payload = {
        "model": settings.jev_model_name,
        "state": state,
        "questions": questions,
    }
    resp = requests.post(
        settings.typesafe_base_url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=settings.jev_timeout_seconds,
    )
    resp.raise_for_status()
    data = resp.json()
    answers = data.get("answers")
    return answers if isinstance(answers, dict) else {}


def evaluate_paper_with_jev(
    candidate: SearchCandidate,
    *,
    research_profile: str,
    positive_titles: list[str],
    negative_titles: list[str],
    settings: Settings,
) -> JevEvalResult:
    answers = call_jev_system_one(
        _build_state(
            candidate,
            research_profile=research_profile,
            positive_titles=positive_titles,
            negative_titles=negative_titles,
        ),
        _build_questions(),
        settings=settings,
    )

    rel_raw = float((answers.get("relevance") or {}).get("score", 0.0))
    rel_conf = float((answers.get("relevance") or {}).get("confidence", 0.0))
    qual_raw = float((answers.get("quality") or {}).get("score", 0.0))
    must_raw = float((answers.get("must_read") or {}).get("noul", 0.0))
    ptype_raw = str((answers.get("paper_type") or {}).get("choice") or "method").strip().lower()
    if ptype_raw not in PAPER_TYPE_LABELS:
        ptype_raw = "method"

    return JevEvalResult(
        relevance=max(0.0, min(1.0, rel_raw / 3.0)),
        quality=max(0.0, min(1.0, qual_raw / 3.0)),
        must_read=max(0.0, min(1.0, must_raw)),
        paper_type=ptype_raw,
        confidence=max(0.0, min(1.0, rel_conf)),
    )


def rerank_with_jev(
    candidates: list[RankedCandidate],
    *,
    research_profile: str,
    positive_titles: list[str],
    negative_titles: list[str],
    settings: Settings,
) -> tuple[list[RankedCandidate], int]:
    """Evaluate top candidates concurrently using TypeSafe AI Jev System-One.

    Returns ``(updated_ranked_list, evaluated_count)``. Never drops candidates if
    individual calls fail; failed items retain their prior local score.
    """
    if not candidates or not (settings.typesafe_api_key or "").strip():
        return candidates, 0

    cap = max(1, min(len(candidates), settings.jev_max_candidates))
    head = list(candidates[:cap])
    tail = list(candidates[cap:])

    results: dict[int, JevEvalResult] = {}
    workers = max(1, min(settings.jev_max_workers, len(head)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {
            pool.submit(
                evaluate_paper_with_jev,
                cand,
                research_profile=research_profile,
                positive_titles=positive_titles,
                negative_titles=negative_titles,
                settings=settings,
            ): idx
            for idx, cand in enumerate(head)
        }
        for fut in as_completed(future_map):
            idx = future_map[fut]
            try:
                results[idx] = fut.result()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Jev 评估单篇候选失败（已跳过）：%s (%s)", head[idx].arxiv_id, exc)

    if not results:
        return candidates, 0

    updated_head: list[RankedCandidate] = []
    for idx, item in enumerate(head):
        ev = results.get(idx)
        if ev is None:
            updated_head.append(item)
            continue

        # Smooth community popularity boost from HF upvotes (0..1)
        hf_boost = min(1.0, math.log1p(max(0, item.upvotes or 0)) / math.log1p(120))
        local_norm = max(0.0, min(1.0, float(item.score or 0.0) / 10.0))
        composite = (
            ev.relevance * 0.55
            + ev.quality * 0.20
            + ev.must_read * 0.15
            + max(hf_boost, local_norm * 0.6) * 0.10
        ) * 10.0

        reason_parts: list[str] = [f"Jev 匹配 {round(ev.relevance * 100)}%"]
        if ev.must_read >= 0.65:
            reason_parts.append("今日必读")
        elif ev.quality >= 0.72:
            reason_parts.append("方法扎实")
        if item.upvotes and item.upvotes >= 5:
            reason_parts.append(f"HF {item.upvotes} 赞")
        if item.reason:
            reason_parts.append(item.reason)

        updated_head.append(
            item.model_copy(
                update={
                    "score": round(composite, 3),
                    "reason": " · ".join(reason_parts),
                    "paper_type": ev.paper_type,
                    "jev_relevance": round(ev.relevance, 3),
                    "jev_quality": round(ev.quality, 3),
                    "jev_must_read": round(ev.must_read, 3),
                }
            )
        )

    combined = sorted(updated_head, key=lambda c: c.score or 0.0, reverse=True) + tail
    return combined, len(results)
