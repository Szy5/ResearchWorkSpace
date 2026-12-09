from __future__ import annotations

from datetime import date, datetime, timezone
import json
import logging
import math
from pathlib import Path
import re

from paper_wiki.core.config import Settings, get_settings
from paper_wiki.discovery import search as search_facade
from paper_wiki.discovery.jev_reranker import rerank_with_jev
from paper_wiki.discovery.models import (
    FeedbackItem,
    RankedCandidate,
    RecommendationPreferences,
    RecommendationSnapshot,
    RecommendationState,
    SavedCandidate,
    SearchCandidate,
    SourceHealth,
    TasteEntry,
)
from paper_wiki.discovery.sources.arxiv_source import infer_arxiv_id_from_slug

logger = logging.getLogger(__name__)

VERSION_SUFFIX_RE = re.compile(r"v\d+$", re.IGNORECASE)
DEFAULT_ARXIV_CATEGORIES = ["cs.AI", "cs.CL", "cs.LG", "cs.CV"]
DEFAULT_PREFERENCES_TEMPLATE = """# 论文透镜 · 研究画像与推荐偏好

## Research Profile
我是一名 AI / CS 方向博士生，重点关注大模型推理、Agent 记忆与工具使用、后训练强化学习（RL/Post-training）以及高效评测与系统架构，偏好方法原创性强、实验扎实的论文。

## arXiv Categories
- cs.AI
- cs.CL
- cs.LG
- cs.CV

## Focus Topics
- agent
- reasoning
- memory

## Exclude Topics
- medical imaging
- radiology
"""


def _normalize_id(arxiv_id: str) -> str:
    clean = arxiv_id.strip().removeprefix("arXiv-").removeprefix("arxiv:")
    return VERSION_SUFFIX_RE.sub("", clean).lower()


def recommendations_dir(settings: Settings) -> Path:
    return settings.resolved_artifacts_dir() / ".recommendations"


def state_path(settings: Settings) -> Path:
    return recommendations_dir(settings) / "state.json"


def preferences_path(settings: Settings) -> Path:
    return recommendations_dir(settings) / "preferences.md"


def load_state(settings: Settings) -> RecommendationState:
    path = state_path(settings)
    if not path.is_file():
        return RecommendationState()
    try:
        return RecommendationState.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("推荐状态文件损坏，已回退为空状态：%s (%s)", path, exc)
        return RecommendationState()


def save_state(state: RecommendationState, settings: Settings) -> None:
    path = state_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(state.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def parse_preferences(content: str) -> RecommendationPreferences:
    """Parse Research Profile / arXiv Categories / Focus Topics / Exclude Topics."""
    profile_lines: list[str] = []
    categories: list[str] = []
    focus: list[str] = []
    exclude: list[str] = []
    section: str | None = None

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#") and not line.startswith("##"):
            continue
        if line.startswith("##"):
            heading = line.lstrip("#").strip().lower()
            if any(token in heading for token in ("profile", "画像", "研究方向", "背景", "direction")):
                section = "profile"
            elif any(token in heading for token in ("categor", "分类", "领域", "arxiv")):
                section = "categories"
            elif any(token in heading for token in ("focus", "关注", "兴趣", "prefer")):
                section = "focus"
            elif any(token in heading for token in ("exclude", "过滤", "排除", "屏蔽", "ignore")):
                section = "exclude"
            else:
                section = None
            continue

        if section == "profile":
            profile_lines.append(line)
            continue

        item = re.sub(r"^[-*•]\s*", "", line).strip()
        if not item:
            continue
        if section == "categories" and item not in categories:
            categories.append(item)
        elif section == "focus" and item not in focus:
            focus.append(item)
        elif section == "exclude" and item not in exclude:
            exclude.append(item)

    return RecommendationPreferences(
        content=content,
        research_profile="\n".join(profile_lines).strip(),
        focus_keywords=focus,
        exclude_keywords=exclude,
        arxiv_categories=categories,
    )


def load_preferences(settings: Settings) -> RecommendationPreferences:
    path = preferences_path(settings)
    if not path.is_file():
        return parse_preferences(DEFAULT_PREFERENCES_TEMPLATE)
    return parse_preferences(path.read_text(encoding="utf-8"))


def save_preferences(content: str, settings: Settings) -> RecommendationPreferences:
    path = preferences_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = content.rstrip() + "\n"
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(normalized, encoding="utf-8")
    tmp.replace(path)
    return parse_preferences(normalized)


def _lookup_snapshot_candidate(arxiv_id: str, settings: Settings) -> RankedCandidate | None:
    key = _normalize_id(arxiv_id)
    latest = recommendations_dir(settings) / "latest.json"
    if not latest.is_file():
        return None
    try:
        snapshot = RecommendationSnapshot.model_validate_json(latest.read_text(encoding="utf-8"))
        for item in (*snapshot.candidates, *snapshot.trending_candidates):
            if _normalize_id(item.arxiv_id) == key:
                return item
    except Exception:
        return None
    return None


def dismiss_candidate(
    arxiv_id: str,
    settings: Settings,
    *,
    title: str = "",
    abstract: str = "",
) -> RecommendationState:
    """Record a paper as disliked/dismissed (negative taste signal) and remove from latest.json."""
    key = _normalize_id(arxiv_id)
    now = datetime.now(timezone.utc).isoformat()
    state = load_state(settings)
    state.dismissed_ids[key] = now
    # Disliking cancels any prior like on the same paper.
    state.liked_ids.pop(key, None)
    state.liked_items.pop(key, None)

    snap_match = _lookup_snapshot_candidate(arxiv_id, settings) if not title else None
    resolved_title = title.strip() or (snap_match.title if snap_match else arxiv_id)
    resolved_abstract = abstract.strip() or (snap_match.abstract if snap_match else "")
    state.dismissed_items[key] = FeedbackItem(
        arxiv_id=arxiv_id.strip(),
        title=resolved_title,
        abstract=resolved_abstract[:1200],
        timestamp=now,
    )
    # Keep feedback store bounded.
    if len(state.dismissed_items) > 120:
        recent_keys = list(state.dismissed_items.keys())[-120:]
        state.dismissed_items = {k: state.dismissed_items[k] for k in recent_keys}
    save_state(state, settings)

    latest = recommendations_dir(settings) / "latest.json"
    if latest.is_file():
        try:
            snapshot = RecommendationSnapshot.model_validate_json(latest.read_text(encoding="utf-8"))
            before = len(snapshot.candidates)
            snapshot.candidates = [item for item in snapshot.candidates if _normalize_id(item.arxiv_id) != key]
            if len(snapshot.candidates) != before:
                snapshot.filtered_counts["dismissed"] = snapshot.filtered_counts.get("dismissed", 0) + (
                    before - len(snapshot.candidates)
                )
                write_snapshot(snapshot, settings)
        except Exception as exc:
            logger.warning("更新 latest.json 移除已忽略论文失败：%s", exc)
    return state


def undismiss_candidate(arxiv_id: str, settings: Settings) -> RecommendationState:
    key = _normalize_id(arxiv_id)
    state = load_state(settings)
    changed = False
    if key in state.dismissed_ids:
        del state.dismissed_ids[key]
        changed = True
    if key in state.dismissed_items:
        del state.dismissed_items[key]
        changed = True
    if changed:
        save_state(state, settings)
    return state


def like_candidate(
    arxiv_id: str,
    settings: Settings,
    *,
    title: str = "",
    abstract: str = "",
) -> RecommendationState:
    """Record a paper as positively relevant (👍 taste signal)."""
    key = _normalize_id(arxiv_id)
    now = datetime.now(timezone.utc).isoformat()
    state = load_state(settings)
    state.liked_ids[key] = now
    state.dismissed_ids.pop(key, None)
    state.dismissed_items.pop(key, None)

    snap_match = _lookup_snapshot_candidate(arxiv_id, settings) if not title else None
    resolved_title = title.strip() or (snap_match.title if snap_match else arxiv_id)
    resolved_abstract = abstract.strip() or (snap_match.abstract if snap_match else "")
    state.liked_items[key] = FeedbackItem(
        arxiv_id=arxiv_id.strip(),
        title=resolved_title,
        abstract=resolved_abstract[:1200],
        timestamp=now,
    )
    if len(state.liked_items) > 120:
        recent_keys = list(state.liked_items.keys())[-120:]
        state.liked_items = {k: state.liked_items[k] for k in recent_keys}
    save_state(state, settings)
    return state


def unlike_candidate(arxiv_id: str, settings: Settings) -> RecommendationState:
    key = _normalize_id(arxiv_id)
    state = load_state(settings)
    changed = False
    if key in state.liked_ids:
        del state.liked_ids[key]
        changed = True
    if key in state.liked_items:
        del state.liked_items[key]
        changed = True
    if changed:
        save_state(state, settings)
    return state


def save_for_later(candidate: SavedCandidate, settings: Settings) -> RecommendationState:
    """Add or update a paper in the user's '稍后读' inbox."""
    key = _normalize_id(candidate.arxiv_id)
    state = load_state(settings)
    remaining = [item for item in state.saved_later if _normalize_id(item.arxiv_id) != key]
    candidate.saved_at = datetime.now(timezone.utc).isoformat()
    state.saved_later = [candidate, *remaining][:200]
    save_state(state, settings)
    return state


def remove_saved_later(arxiv_id: str, settings: Settings) -> RecommendationState:
    key = _normalize_id(arxiv_id)
    state = load_state(settings)
    before = len(state.saved_later)
    state.saved_later = [item for item in state.saved_later if _normalize_id(item.arxiv_id) != key]
    if len(state.saved_later) != before:
        save_state(state, settings)
    return state


def _existing_library_ids(settings: Settings) -> set[str]:
    artifacts_dir = settings.resolved_artifacts_dir()
    if not artifacts_dir.is_dir():
        return set()
    known: set[str] = set()
    for manifest_path in artifacts_dir.glob("*/manifest.json"):
        slug = manifest_path.parent.name
        inferred = infer_arxiv_id_from_slug(slug)
        if inferred:
            known.add(_normalize_id(inferred))
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            arxiv_id = str((payload.get("paper") or {}).get("arxiv_id") or "").strip()
            if arxiv_id:
                known.add(_normalize_id(arxiv_id))
        except Exception:
            continue
    return known


def _load_local_taste_corpus(
    settings: Settings,
    state: RecommendationState,
    prefs: RecommendationPreferences,
) -> tuple[list[TasteEntry], list[TasteEntry]]:
    """Build positive and negative taste corpora purely from local signals (zero Zotero)."""
    positives: list[TasteEntry] = []
    negatives: list[TasteEntry] = []
    now = datetime.now(timezone.utc)

    # 1. Explicit Research Profile + Focus Topics (cold-start anchor)
    profile_parts: list[str] = []
    if prefs.research_profile:
        profile_parts.append(prefs.research_profile)
    if prefs.focus_keywords:
        profile_parts.append("Focus topics: " + ", ".join(prefs.focus_keywords))
    if profile_parts:
        positives.append(
            TasteEntry(
                title="我的研究画像",
                abstract="\n".join(profile_parts),
                date_added=now,
                source="profile",
                weight=2.0,
            )
        )

    # 2. Explicit 👍 liked papers (strong positive signal)
    for item in state.liked_items.values():
        try:
            ts = datetime.fromisoformat(item.timestamp.replace("Z", "+00:00"))
        except Exception:
            ts = now
        positives.append(
            TasteEntry(
                title=item.title or item.arxiv_id,
                abstract=item.abstract or item.title,
                date_added=ts,
                source="liked",
                weight=1.6,
            )
        )

    # 3. Local PaperLens library papers (artifacts/*/manifest.json)
    artifacts_dir = settings.resolved_artifacts_dir()
    if artifacts_dir.is_dir():
        for manifest_path in artifacts_dir.glob("*/manifest.json"):
            try:
                payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                paper = payload.get("paper") or {}
                title = str(paper.get("title") or "").strip()
                abstract = str(paper.get("abstract") or "").strip()
                if not title and not abstract:
                    continue
                raw_ts = str(payload.get("updated_at") or paper.get("added_date") or "")
                try:
                    ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=timezone.utc)
                except Exception:
                    ts = now
                positives.append(
                    TasteEntry(
                        title=title or manifest_path.parent.name,
                        abstract=abstract or title,
                        date_added=ts,
                        source="library",
                        weight=1.2 if paper.get("reviewed") else 1.0,
                    )
                )
            except Exception:
                continue

    # 4. Explicit 👎 dismissed papers (negative signal)
    for item in state.dismissed_items.values():
        if not item.title and not item.abstract:
            continue
        try:
            ts = datetime.fromisoformat(item.timestamp.replace("Z", "+00:00"))
        except Exception:
            ts = now
        negatives.append(
            TasteEntry(
                title=item.title or item.arxiv_id,
                abstract=item.abstract or item.title,
                date_added=ts,
                source="dismissed",
                weight=1.0,
            )
        )

    return positives, negatives


def _merge_candidate_pools(
    arxiv_items: list[SearchCandidate],
    hf_items: list[SearchCandidate],
) -> list[SearchCandidate]:
    """Merge arXiv daily and HF Daily Papers, preserving HF community signals on overlap."""
    by_id: dict[str, SearchCandidate] = {}
    order: list[str] = []

    for item in hf_items:
        key = _normalize_id(item.arxiv_id)
        if not key:
            continue
        by_id[key] = item
        order.append(key)

    for item in arxiv_items:
        key = _normalize_id(item.arxiv_id)
        if not key:
            continue
        existing = by_id.get(key)
        if existing is None:
            by_id[key] = item
            order.append(key)
        else:
            # Keep HF upvotes/comments while preferring richer abstract/authors if missing.
            by_id[key] = existing.model_copy(
                update={
                    "abstract": existing.abstract or item.abstract,
                    "authors": existing.authors or item.authors,
                    "venue": existing.venue or item.venue,
                }
            )

    return [by_id[k] for k in order]


def run(
    max_papers: int | None = None,
    *,
    arxiv_query: str | None = None,
    settings: Settings | None = None,
) -> RecommendationSnapshot:
    """生成每日 AI/CS 前沿推荐（本地画像+论文库+👍👎反馈 + arXiv/HF双源 + Jev精排）。"""
    settings = settings or get_settings()
    max_papers = max_papers or settings.max_paper_num
    now_iso = datetime.now(timezone.utc).isoformat()
    today_iso = date.today().isoformat()

    logger.info("开始生成每日推荐")
    state = load_state(settings)
    prefs = load_preferences(settings)
    query = (
        arxiv_query
        or ("+".join(prefs.arxiv_categories) if prefs.arxiv_categories else "")
        or settings.arxiv_query
    )
    source_statuses: list[SourceHealth] = []

    # 1. 构建本地口味语料（研究画像 + 👍 论文 + 本地论文库 + 👎 负样本，零 Zotero 依赖）
    positives, negatives = _load_local_taste_corpus(settings, state, prefs)
    if positives:
        source_statuses.append(
            SourceHealth(
                source="profile",
                status="ok",
                message=f"已加载本地口味信号（{len(positives)} 条正向 · {len(negatives)} 条负向）",
                item_count=len(positives),
                bookmark=now_iso,
            )
        )
    else:
        source_statuses.append(
            SourceHealth(
                source="profile",
                status="degraded",
                message="尚未填写研究画像或收录论文，建议先补充研究方向以提升推荐准度",
                item_count=0,
                bookmark=state.bookmarks.get("profile"),
            )
        )

    # 2. 拉取 arXiv 每日候选池
    logger.info("正在拉取 arXiv 候选池：%s", query)
    arxiv_items: list[SearchCandidate] = []
    arxiv_ok = False
    try:
        arxiv_items = search_facade.daily_candidates(
            query,
            max_results=max(settings.recommend_candidate_pool_size, max_papers),
            settings=settings,
        )
        arxiv_ok = True
        source_statuses.append(
            SourceHealth(
                source="arxiv",
                status="ok",
                message=f"已拉取 {len(arxiv_items)} 篇 arXiv 候选论文（{query}）",
                item_count=len(arxiv_items),
                bookmark=now_iso,
            )
        )
    except Exception as exc:
        logger.warning("arXiv 候选拉取失败（保持原游标不变）：%s", exc)
        source_statuses.append(
            SourceHealth(
                source="arxiv",
                status="unreadable",
                message=f"arXiv 不可达：{exc}",
                item_count=0,
                bookmark=state.bookmarks.get("arxiv"),
            )
        )

    # 3. 拉取 Hugging Face Daily Papers 社区热榜
    logger.info("正在拉取 Hugging Face Daily Papers")
    hf_items: list[SearchCandidate] = []
    hf_ok = False
    try:
        hf_items = search_facade.hf_daily_candidates(limit=50, settings=settings)
        hf_ok = True
        source_statuses.append(
            SourceHealth(
                source="hf_daily",
                status="ok",
                message=f"已拉取 {len(hf_items)} 篇 Hugging Face 今日热门",
                item_count=len(hf_items),
                bookmark=now_iso,
            )
        )
    except Exception as exc:
        logger.warning("HF Daily Papers 拉取失败：%s", exc)
        source_statuses.append(
            SourceHealth(
                source="hf_daily",
                status="unreadable",
                message=f"HF Daily 不可达：{exc}",
                item_count=0,
                bookmark=state.bookmarks.get("hf_daily"),
            )
        )

    candidates = _merge_candidate_pools(arxiv_items, hf_items)

    # 4. 过滤已忽略、已入库、偏好排除与历史去重
    library_ids = _existing_library_ids(settings)
    filtered_counts = {
        "dismissed": 0,
        "already_in_library": 0,
        "excluded_by_preference": 0,
        "previously_recommended": 0,
    }
    fresh_pool: list[SearchCandidate] = []
    seen_fallback_pool: list[SearchCandidate] = []
    for cand in candidates:
        key = _normalize_id(cand.arxiv_id)
        if key and key in state.dismissed_ids:
            filtered_counts["dismissed"] += 1
            continue
        if key and key in library_ids:
            filtered_counts["already_in_library"] += 1
            continue
        haystack = f"{cand.title} {cand.abstract}".casefold()
        if any(kw.casefold() in haystack for kw in prefs.exclude_keywords):
            filtered_counts["excluded_by_preference"] += 1
            continue
        if key and key in state.seen_ids and state.seen_ids[key] != today_iso:
            filtered_counts["previously_recommended"] += 1
            seen_fallback_pool.append(cand)
            continue
        fresh_pool.append(cand)

    effective_pool = (
        fresh_pool
        if len(fresh_pool) >= max_papers or not seen_fallback_pool
        else [*fresh_pool, *seen_fallback_pool[: max(0, max_papers - len(fresh_pool))]]
    )

    # 5. 第一阶段：本地语义粗排（正向相似度 - 负向相似度）+ 关键词加权
    logger.info("正在计算本地语义粗排")
    ranked, local_degraded = _rerank(
        effective_pool,
        positives,
        negatives=negatives,
        model_name=settings.recommend_embedding_model,
    )
    preferences_applied = bool(
        prefs.research_profile or prefs.focus_keywords or prefs.exclude_keywords or prefs.arxiv_categories
    )
    if prefs.focus_keywords and ranked:
        ranked = _apply_focus_boost(ranked, prefs.focus_keywords)

    # 6. 第二阶段：Jev System-One 多维并行精排（相关性 / 含金量 / 类型分类 / 必读判断）
    jev_used = False
    jev_evaluated = 0
    if ranked and (settings.typesafe_api_key or "").strip():
        logger.info("正在使用 Jev System-One 精排 Top 候选")
        profile_text = prefs.research_profile
        if prefs.focus_keywords:
            profile_text = (profile_text + "\nFocus topics: " + ", ".join(prefs.focus_keywords)).strip()
        if prefs.exclude_keywords:
            profile_text = (profile_text + "\nExclude topics: " + ", ".join(prefs.exclude_keywords)).strip()
        pos_titles = [e.title for e in positives if e.source != "profile"][:8]
        neg_titles = [e.title for e in negatives][:6]
        ranked, jev_evaluated = rerank_with_jev(
            ranked,
            research_profile=profile_text,
            positive_titles=pos_titles,
            negative_titles=neg_titles,
            settings=settings,
        )
        if jev_evaluated > 0:
            jev_used = True
            source_statuses.append(
                SourceHealth(
                    source="jev",
                    status="ok",
                    message=f"Jev ({settings.jev_model_name}) 已完成 {jev_evaluated} 篇多维精排与类型标注",
                    item_count=jev_evaluated,
                    bookmark=now_iso,
                )
            )
        else:
            source_statuses.append(
                SourceHealth(
                    source="jev",
                    status="degraded",
                    message="Jev 精排暂不可用，已回退本地排序",
                    item_count=0,
                    bookmark=state.bookmarks.get("jev"),
                )
            )

    degraded = (local_degraded and not jev_used) or (not arxiv_ok and not hf_ok)

    # Build clean Today's Trending list (HF Daily Papers, excluding dismissed)
    jev_by_id = {_normalize_id(item.arxiv_id): item for item in ranked if item.arxiv_id}
    trending_list: list[RankedCandidate] = []
    for item in hf_items:
        key = _normalize_id(item.arxiv_id)
        if key in state.dismissed_ids:
            continue
        enriched = jev_by_id.get(key)
        if enriched is not None:
            trending_list.append(enriched)
        else:
            reason = f"HF 今日热门 · {item.upvotes} 赞" if item.upvotes else "HF 今日精选"
            trending_list.append(_ranked(item, float(item.upvotes or 0), reason))
        if len(trending_list) >= 20:
            break

    selected = ranked[:max_papers]
    snapshot = RecommendationSnapshot(
        date=date.today(),
        generated_at=datetime.now(timezone.utc),
        corpus_size=len(positives),
        candidate_pool_size=len(candidates),
        candidates=selected,
        trending_candidates=trending_list,
        degraded=degraded,
        jev_used=jev_used,
        jev_evaluated_count=jev_evaluated,
        source_statuses=source_statuses,
        filtered_counts=filtered_counts,
        preferences_applied=preferences_applied,
    )
    dated_path, _ = snapshot_paths(snapshot.date, settings)
    write_snapshot(snapshot, settings)

    # 7. 仅在快照落盘且数据源成功后再推进 bookmark 与 ledger
    if positives:
        state.bookmarks["profile"] = now_iso
    if arxiv_ok:
        state.bookmarks["arxiv"] = now_iso
    if hf_ok:
        state.bookmarks["hf_daily"] = now_iso
    if jev_used:
        state.bookmarks["jev"] = now_iso
    if arxiv_ok or hf_ok:
        for item in selected:
            key = _normalize_id(item.arxiv_id)
            if key:
                state.seen_ids[key] = today_iso
        if len(state.seen_ids) > 1000:
            items = list(state.seen_ids.items())[-1000:]
            state.seen_ids = dict(items)
    save_state(state, settings)

    logger.info("已写入推荐快照：%s", dated_path)
    logger.info(
        "推荐生成完成：candidates=%d, trending=%d, jev=%s, degraded=%s",
        len(snapshot.candidates),
        len(snapshot.trending_candidates),
        jev_used,
        degraded,
    )
    return snapshot


def _apply_focus_boost(ranked: list[RankedCandidate], focus_keywords: list[str]) -> list[RankedCandidate]:
    boosted: list[RankedCandidate] = []
    for item in ranked:
        haystack = f"{item.title} {item.abstract}".casefold()
        matched = [kw for kw in focus_keywords if kw.casefold() in haystack]
        if matched:
            base = float(item.score or 0.0)
            bonus = min(3.0, 1.5 * len(matched))
            prefix = f"命中关注：{' / '.join(matched[:2])}"
            reason = f"{prefix} · {item.reason}" if item.reason else prefix
            boosted.append(item.model_copy(update={"score": base + bonus, "reason": reason}))
        else:
            boosted.append(item)
    return sorted(boosted, key=lambda candidate: candidate.score or 0.0, reverse=True)


def snapshot_paths(snapshot_date: date, settings: Settings) -> tuple[Path, Path]:
    output_dir = recommendations_dir(settings)
    return output_dir / f"{snapshot_date.isoformat()}.json", output_dir / "latest.json"


def write_snapshot(snapshot: RecommendationSnapshot, settings: Settings) -> None:
    dated_path, latest_path = snapshot_paths(snapshot.date, settings)
    dated_path.parent.mkdir(parents=True, exist_ok=True)
    payload = snapshot.model_dump_json(indent=2)
    dated_path.write_text(payload, encoding="utf-8")
    latest_path.write_text(payload, encoding="utf-8")


def _rerank(
    candidates: list[SearchCandidate],
    corpus: list[TasteEntry],
    *,
    negatives: list[TasteEntry] | None = None,
    model_name: str = "avsolatorio/GIST-small-Embedding-v0",
) -> tuple[list[RankedCandidate], bool]:
    if not candidates:
        return [], False
    if not corpus:
        # Sort by HF community upvotes if no local corpus yet.
        ordered = sorted(candidates, key=lambda c: c.upvotes or 0, reverse=True)
        return [_ranked(candidate, float(candidate.upvotes or 0) * 0.05, "") for candidate in ordered], True

    ordered_corpus = sorted(corpus, key=lambda entry: (entry.weight, entry.date_added), reverse=True)
    raw_weights = [
        decay * max(0.2, entry.weight)
        for decay, entry in zip(_time_decay_weights(len(ordered_corpus)), ordered_corpus)
    ]
    total_w = sum(raw_weights) or 1.0
    weights = [w / total_w for w in raw_weights]
    neg_list = negatives or []

    try:
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(model_name)
        candidate_embeddings = model.encode([_candidate_text(candidate) for candidate in candidates])
        corpus_embeddings = model.encode([entry.abstract or entry.title for entry in ordered_corpus])
        similarity = _cosine_similarity_matrix(candidate_embeddings, corpus_embeddings)
        neg_similarity = (
            _cosine_similarity_matrix(
                candidate_embeddings,
                model.encode([entry.abstract or entry.title for entry in neg_list]),
            )
            if neg_list
            else None
        )
    except Exception as exc:
        logger.warning("sentence-transformers不可用，本地粗排降级：%s", exc)
        ordered = sorted(candidates, key=lambda c: c.upvotes or 0, reverse=True)
        return [_ranked(candidate, 0.0, "") for candidate in ordered], True

    scored: list[RankedCandidate] = []
    for row_index, candidate in enumerate(candidates):
        sims = similarity[row_index]
        pos_score = sum(sim * weight for sim, weight in zip(sims, weights))
        neg_penalty = 0.0
        if neg_similarity is not None and neg_similarity[row_index]:
            neg_penalty = max(0.0, max(neg_similarity[row_index])) * 0.35
        hf_bonus = min(0.15, math.log1p(max(0, candidate.upvotes or 0)) * 0.03)
        score = max(0.0, (pos_score - neg_penalty + hf_bonus)) * 10
        best_index = max(range(len(sims)), key=lambda index: sims[index]) if sims else 0
        best_entry = ordered_corpus[best_index]
        if best_entry.source == "profile":
            reason = f"匹配研究画像 {max(0.0, sims[best_index]) * 100:.0f}%"
        else:
            reason = f'与 "{best_entry.title}" 相似度{max(0.0, sims[best_index]) * 100:.0f}%'
        scored.append(_ranked(candidate, score, reason))
    return sorted(scored, key=lambda candidate: candidate.score or 0.0, reverse=True), False


def _time_decay_weights(size: int) -> list[float]:
    raw = [1 / (1 + math.log10(index + 1)) for index in range(size)]
    total = sum(raw) or 1.0
    return [value / total for value in raw]


def _cosine_similarity_matrix(left: object, right: object) -> list[list[float]]:
    try:
        import numpy as np

        left_array = np.asarray(left, dtype=float)
        right_array = np.asarray(right, dtype=float)
        left_norm = np.linalg.norm(left_array, axis=1, keepdims=True)
        right_norm = np.linalg.norm(right_array, axis=1, keepdims=True).T
        denom = np.maximum(left_norm * right_norm, 1e-12)
        return ((left_array @ right_array.T) / denom).tolist()
    except Exception:
        return _cosine_similarity_matrix_plain(left, right)


def _cosine_similarity_matrix_plain(left: object, right: object) -> list[list[float]]:
    left_rows = [list(map(float, row)) for row in left]  # type: ignore[arg-type]
    right_rows = [list(map(float, row)) for row in right]  # type: ignore[arg-type]
    result: list[list[float]] = []
    for left_row in left_rows:
        left_norm = math.sqrt(sum(value * value for value in left_row)) or 1.0
        row: list[float] = []
        for right_row in right_rows:
            right_norm = math.sqrt(sum(value * value for value in right_row)) or 1.0
            dot = sum(a * b for a, b in zip(left_row, right_row))
            row.append(dot / (left_norm * right_norm))
        result.append(row)
    return result


def _candidate_text(candidate: SearchCandidate) -> str:
    return f"{candidate.title}. {candidate.abstract}" if candidate.abstract else candidate.title


def _ranked(candidate: SearchCandidate, score: float, reason: str) -> RankedCandidate:
    data = candidate.model_dump()
    data["score"] = float(score)
    data["reason"] = reason
    return RankedCandidate.model_validate(data)
