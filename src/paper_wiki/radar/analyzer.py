from __future__ import annotations

from collections import Counter
from datetime import date
import logging
import math
import re
from typing import Iterable

import networkx as nx
import numpy as np

from paper_wiki.core.config import Settings, get_settings
from paper_wiki.radar.charts import zh_cluster_label
from paper_wiki.radar.models import (
    BurstTermStat,
    CategoryPairStat,
    HfHighlightItem,
    LabHighlightGroup,
    RadarPaper,
    RadarWatchlist,
    TopicCluster,
    TrackVolumeStat,
    WeeklyRadarAnalysis,
    WeeklyRadarStats,
)
from paper_wiki.radar.referee import compute_composite_score

logger = logging.getLogger(__name__)

TOKEN_RE = re.compile(r"[a-z][a-z0-9\-]{2,}")
STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "our", "can", "into",
    "via", "using", "based", "towards", "toward", "paper", "propose", "proposed", "method",
    "methods", "approach", "framework", "model", "models", "results", "show", "shows",
    "performance", "task", "tasks", "data", "large", "language", "learning", "training",
    "new", "state", "art", "existing", "while", "more", "than", "also", "such", "these",
    "their", "which", "over", "between", "across", "under", "through", "however", "both",
    "have", "has", "been", "were", "was", "not", "but", "all", "its", "may", "one",
    "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "first", "second", "third", "high", "low", "well", "better", "best", "improve", "improved",
    "improving", "improves", "fixed", "then", "outperform", "outperforms", "demonstrate", "demonstrates", "achieve",
    "achieves", "significantly", "effective", "effectively", "study", "work", "recent",
    "problem", "problems", "different", "various", "many", "most", "other", "only", "when",
    "where", "what", "how", "why", "about", "after", "before", "without", "within",
    "further", "moreover", "finally", "thus", "hence", "especially", "often", "still",
    "introduce", "present", "presents", "evaluate", "evaluated", "experiments", "experimental",
    "analysis", "system", "systems", "neural", "deep", "network", "networks", "human",
    "time", "real", "world", "scale", "open", "source", "code", "available", "https", "http",
    "github", "com", "arxiv", "org", "preprint", "llms", "llm", "ai", "ml",
    # Extra high-frequency academic filler tokens that pollute topic clusters & burst lists
    "each", "same", "every", "some", "very", "much", "even", "just", "make", "makes",
    "made", "take", "takes", "used", "uses", "need", "needs", "find", "found", "shown",
    "give", "gives", "given", "allow", "allows", "enable", "enables", "provide", "provides",
    "require", "requires", "obtain", "reduce", "reduces", "increase", "increases", "remain",
    "remains", "usually", "typically", "therefore", "although", "because", "whether", "whose",
    "those", "them", "they", "onto", "among", "during", "since", "until", "against", "around",
    "upon", "error", "errors", "accuracy", "success", "prediction", "predictions", "current",
    "previous", "novel", "simple", "complex", "general", "specific", "standard", "common",
    "major", "key", "main", "core", "true", "full", "small", "long", "short", "fast", "slow",
    "hard", "soft", "close", "free", "base", "fine", "zero", "single", "multi", "multiple",
    "several", "certain", "similar", "additional", "potential", "significant", "substantial",
    "consistent", "efficient", "robust", "reliable", "practical", "challenging", "limited",
    "critical", "important", "crucial", "essential", "fundamental", "number", "level", "type",
    "form", "step", "steps", "case", "cases", "set", "sets", "part", "rate", "cost", "score",
    "scores", "metric", "metrics", "value", "values", "space", "states", "point", "points",
    "target", "input", "output", "feature", "features", "layer", "layers", "sample", "samples",
    "test", "tests", "eval", "across", "beyond", "under", "while", "using", "across",
    "dataset", "datasets", "quality", "information", "process", "structure", "representation",
    "representations", "knowledge", "context", "design", "strategy", "behavior", "distribution",
    "function", "functions", "parameter", "parameters", "weight", "weights", "loss", "gradient",
}


def assign_deterministic_tracks(papers: list[RadarPaper], watchlist: RadarWatchlist) -> list[RadarPaper]:
    """Assign each paper to a fixed research track using weighted title/abstract keyword scoring."""
    updated: list[RadarPaper] = []
    for paper in papers:
        if paper.jev_track:
            updated.append(paper.model_copy(update={"track": paper.jev_track}))
            continue
        title_l = paper.title.lower()
        abstract_l = paper.abstract.lower()
        best_label = "Other"
        best_score = 0.0
        for rule in watchlist.tracks:
            score = 0.0
            for kw in rule.keywords:
                token = kw.lower().strip()
                if not token:
                    continue
                if token in title_l:
                    score += 3.0
                elif token in abstract_l:
                    score += 1.0
            if score > best_score:
                best_score = score
                best_label = rule.label
        updated.append(paper.model_copy(update={"track": best_label}))
    return updated


def _extract_phrases(paper: RadarPaper) -> set[str]:
    text = f"{paper.title}. {paper.abstract}".lower()
    tokens = [tok for tok in TOKEN_RE.findall(text) if tok not in STOPWORDS and not tok.isdigit()]
    phrases: set[str] = set()
    for tok in tokens:
        if len(tok) >= 4:
            phrases.add(tok)
    for i in range(len(tokens) - 1):
        w1, w2 = tokens[i], tokens[i + 1]
        if w1 != w2:
            phrases.add(f"{w1} {w2}")
    return phrases


def compute_burst_terms(
    current_papers: list[RadarPaper],
    historical_by_week: dict[str, list[RadarPaper]],
    *,
    top_k: int = 12,
) -> list[BurstTermStat]:
    """Detect emerging terms whose document frequency spiked relative to recent baseline weeks."""
    if not current_papers:
        return []
    n_curr = len(current_papers)
    curr_df: Counter[str] = Counter()
    for paper in current_papers:
        for phrase in _extract_phrases(paper):
            curr_df[phrase] += 1

    min_df = 2 if n_curr < 30 else max(3, int(n_curr * 0.015))

    hist_weeks = [papers for papers in historical_by_week.values() if papers]
    base_rates: dict[str, float] = {}
    base_counts: dict[str, float] = {}
    if hist_weeks:
        per_week_df: list[tuple[int, Counter[str]]] = []
        for week_papers in hist_weeks:
            c: Counter[str] = Counter()
            for p in week_papers:
                for phrase in _extract_phrases(p):
                    c[phrase] += 1
            per_week_df.append((len(week_papers), c))
        for term in curr_df:
            rates = [cnt.get(term, 0) / max(1, total) for total, cnt in per_week_df]
            counts = [cnt.get(term, 0) for _, cnt in per_week_df]
            base_rates[term] = sum(rates) / len(rates)
            base_counts[term] = sum(counts) / len(counts)

    eps = 0.005
    scored: list[BurstTermStat] = []
    for term, df in curr_df.items():
        if df < min_df:
            continue
        p_curr = df / n_curr
        p_base = base_rates.get(term, 0.0)
        # Prefer multi-word technical phrases slightly over single words
        phrase_weight = 1.25 if " " in term else 1.0
        burst = ((p_curr + eps) / (p_base + eps)) * math.log1p(df) * phrase_weight
        scored.append(
            BurstTermStat(
                term=term,
                current_count=df,
                baseline_avg=round(base_counts.get(term, 0.0), 2),
                burst_score=round(burst, 3),
            )
        )

    scored.sort(key=lambda item: (item.burst_score, item.current_count), reverse=True)
    # Remove redundant unigrams already covered by higher-ranked bigrams
    final: list[BurstTermStat] = []
    chosen_terms: list[str] = []
    for item in scored:
        if " " not in item.term and any(item.term in chosen.split() for chosen in chosen_terms):
            continue
        final.append(item)
        chosen_terms.append(item.term)
        if len(final) >= top_k:
            break
    return final


def _build_tfidf_vectors(papers: list[RadarPaper], *, max_features: int = 2000) -> np.ndarray:
    """Deterministic pure-NumPy TF-IDF L2-normalized document vectors (zero external download)."""
    n_docs = len(papers)
    if n_docs == 0:
        return np.zeros((0, 0), dtype=np.float32)

    doc_tokens: list[list[str]] = []
    df: Counter[str] = Counter()
    for paper in papers:
        raw_tokens = [
            tok
            for tok in TOKEN_RE.findall(f"{paper.title} {paper.title} {paper.abstract}".lower())
            if tok not in STOPWORDS and len(tok) >= 3
        ]
        bigrams = [f"{raw_tokens[i]}_{raw_tokens[i+1]}" for i in range(len(raw_tokens) - 1)]
        tokens = raw_tokens + bigrams
        doc_tokens.append(tokens)
        for tok in set(tokens):
            df[tok] += 1

    vocab = [tok for tok, count in df.most_common(max_features) if count >= 2 or n_docs < 10]
    if not vocab:
        vocab = [tok for tok, _ in df.most_common(max_features)]
    vocab_idx = {tok: idx for idx, tok in enumerate(vocab)}
    mat = np.zeros((n_docs, len(vocab)), dtype=np.float32)
    if not vocab:
        return mat

    for row_idx, tokens in enumerate(doc_tokens):
        tf = Counter(tokens)
        for tok, count in tf.items():
            col = vocab_idx.get(tok)
            if col is not None:
                idf = math.log((1.0 + n_docs) / (1.0 + df[tok])) + 1.0
                mat[row_idx, col] = (1.0 + math.log(count)) * idf

    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return mat / norms


def _try_cached_embeddings(papers: list[RadarPaper], settings: Settings) -> np.ndarray | None:
    """Use locally cached SentenceTransformer when available without triggering network downloads."""
    try:
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(settings.recommend_embedding_model, local_files_only=True)
        texts = [f"{p.title}. {p.abstract[:600]}" for p in papers]
        vecs = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vecs, dtype=np.float32)
    except Exception:  # noqa: BLE001
        return None


def cluster_weekly_papers(
    papers: list[RadarPaper],
    *,
    settings: Settings | None = None,
    use_cached_embeddings: bool = True,
    k_neighbors: int = 12,
    min_cluster_size: int = 3,
) -> tuple[list[RadarPaper], list[TopicCluster]]:
    """Build a cosine kNN graph and detect topic clusters via NetworkX Louvain communities."""
    settings = settings or get_settings()
    if len(papers) < 4:
        return papers, []

    vectors = _try_cached_embeddings(papers, settings) if use_cached_embeddings else None
    sim_threshold = 0.52 if vectors is not None else 0.14
    if vectors is None or vectors.size == 0:
        vectors = _build_tfidf_vectors(papers)
        sim_threshold = 0.14

    if vectors.size == 0 or vectors.shape[1] == 0:
        return papers, []

    sim_matrix = vectors @ vectors.T
    np.fill_diagonal(sim_matrix, 0.0)

    graph = nx.Graph()
    for idx in range(len(papers)):
        graph.add_node(idx)

    k = min(k_neighbors, len(papers) - 1)
    for idx in range(len(papers)):
        row = sim_matrix[idx]
        if k <= 0:
            continue
        top_indices = np.argpartition(row, -k)[-k:]
        for nbr in top_indices:
            weight = float(row[nbr])
            if weight >= sim_threshold and nbr != idx:
                graph.add_edge(idx, int(nbr), weight=weight)

    if graph.number_of_edges() == 0:
        return papers, []

    communities = nx.community.louvain_communities(graph, weight="weight", resolution=1.1, seed=42)
    effective_min = min_cluster_size if len(papers) >= 12 else 2

    clusters: list[TopicCluster] = []
    paper_cluster_map: dict[str, str] = {}

    for raw_idx, community in enumerate(sorted(communities, key=len, reverse=True)):
        if len(community) < effective_min:
            continue
        member_indices = sorted(community)
        members = [papers[i] for i in member_indices]
        cluster_id = f"C{len(clusters) + 1:02d}"

        # Extract top cluster keywords by intra-cluster document frequency
        kw_counter: Counter[str] = Counter()
        for m in members:
            for phrase in _extract_phrases(m):
                kw_counter[phrase] += 1
        top_kws = [term for term, _ in kw_counter.most_common(4)]
        label = " / ".join(top_kws[:3]) if top_kws else f"Topic {cluster_id}"

        # Pick centroid + highest-scoring representative papers
        centroid = vectors[member_indices].mean(axis=0)
        c_norm = float(np.linalg.norm(centroid))
        if c_norm > 0:
            centroid = centroid / c_norm
        rep_ranked = sorted(
            member_indices,
            key=lambda i: (
                float(vectors[i] @ centroid) * 0.55
                + min(1.0, papers[i].composite_score / 10.0) * 0.45
            ),
            reverse=True,
        )
        representative_ids = [papers[i].arxiv_id for i in rep_ranked[:3]]

        hf_hits = sum(1 for m in members if m.hf_upvotes > 0)
        hf_upvotes = sum(m.hf_upvotes for m in members)
        code_rate = round(sum(1 for m in members if m.code_urls) / len(members), 3)
        jev_vals = [m.jev_quality for m in members if m.jev_quality is not None]
        avg_jev = round(sum(jev_vals) / len(jev_vals), 3) if jev_vals else None
        lab_ratio = sum(1 for m in members if m.matched_industry_labs or m.matched_academic_groups) / len(members)
        breakout = round(
            (math.log1p(hf_upvotes) + (avg_jev or 0.5) * 2.0) * (1.0 + lab_ratio) / math.sqrt(max(2, len(members))),
            3,
        )

        for m in members:
            paper_cluster_map[m.arxiv_id] = cluster_id

        used_zh_labels = {c.zh_label for c in clusters if c.zh_label}
        zh_label = zh_cluster_label(top_kws, label, used_labels=used_zh_labels)
        clusters.append(
            TopicCluster(
                cluster_id=cluster_id,
                label=label,
                zh_label=zh_label,
                keywords=top_kws,
                paper_ids=[m.arxiv_id for m in members],
                representative_ids=representative_ids,
                paper_count=len(members),
                hf_hit_count=hf_hits,
                hf_total_upvotes=hf_upvotes,
                avg_jev_quality=avg_jev,
                code_rate=code_rate,
                breakout_score=breakout,
            )
        )
        if len(clusters) >= 14:
            break

    updated_papers = [
        p.model_copy(update={"cluster_id": paper_cluster_map.get(p.arxiv_id)})
        for p in papers
    ]
    return updated_papers, clusters


def build_part2_and_part3_selections(
    papers: list[RadarPaper],
    watchlist: RadarWatchlist,
    *,
    max_papers_per_lab: int = 3,
    hf_top_n: int = 10,
) -> tuple[list[LabHighlightGroup], list[LabHighlightGroup], list[HfHighlightItem]]:
    """Build curated Part 2A (Industry), Part 2B (Academic PIs), and deduplicated Part 3 (HF Top N)."""
    by_score = lambda p: (p.composite_score, p.hf_upvotes, 1 if p.code_urls else 0, p.arxiv_id)

    industry_rule_map = {rule.name: rule for rule in watchlist.industry_labs}
    academic_rule_map = {rule.name: rule for rule in watchlist.academic_groups}

    covered_in_part2: dict[str, str] = {}

    # Part 2A: Industry Labs
    industry_buckets: dict[str, list[RadarPaper]] = {}
    for paper in papers:
        for lab_name in paper.matched_industry_labs:
            industry_buckets.setdefault(lab_name, []).append(paper)

    industry_groups: list[LabHighlightGroup] = []
    for rule in watchlist.industry_labs:
        bucket = industry_buckets.get(rule.name)
        if not bucket:
            continue
        ranked = sorted(bucket, key=by_score, reverse=True)
        cap = min(rule.max_featured, max_papers_per_lab)
        featured: list[str] = []
        overflow: list[str] = []
        for paper in ranked:
            if len(featured) < cap and paper.arxiv_id not in covered_in_part2:
                featured.append(paper.arxiv_id)
                covered_in_part2[paper.arxiv_id] = rule.name
            else:
                overflow.append(paper.arxiv_id)
        if not featured and overflow:
            # Ensure a lab with only co-authored papers still surfaces its top representative
            featured.append(overflow.pop(0))
        industry_groups.append(
            LabHighlightGroup(
                entity_id=rule.id,
                entity_name=rule.name,
                entity_kind="industry",
                region=rule.region,
                subtitle="全球一线 AI 实验室" if rule.region == "global" else "国内一线 AI 实验室",
                total_papers=len(ranked),
                featured_ids=featured,
                overflow_ids=overflow,
            )
        )
    industry_groups.sort(key=lambda g: (g.total_papers, len(g.featured_ids)), reverse=True)

    # Part 2B: Core Academic Groups (PI-tracked)
    academic_buckets: dict[str, list[RadarPaper]] = {}
    for paper in papers:
        for group_name in paper.matched_academic_groups:
            academic_buckets.setdefault(group_name, []).append(paper)

    academic_groups: list[LabHighlightGroup] = []
    for rule in watchlist.academic_groups:
        bucket = academic_buckets.get(rule.name)
        if not bucket:
            continue
        ranked = sorted(bucket, key=by_score, reverse=True)
        cap = min(rule.max_featured, max_papers_per_lab)
        featured = []
        overflow = []
        for paper in ranked:
            if len(featured) < cap and paper.arxiv_id not in covered_in_part2:
                featured.append(paper.arxiv_id)
                covered_in_part2[paper.arxiv_id] = rule.name
            else:
                overflow.append(paper.arxiv_id)
        if not featured and overflow:
            featured.append(overflow.pop(0))
        pi_preview = ", ".join(rule.pis[:3])
        academic_groups.append(
            LabHighlightGroup(
                entity_id=rule.id,
                entity_name=rule.name,
                entity_kind="academic",
                region=rule.region,
                subtitle=f"{rule.institution} · PI: {pi_preview}",
                total_papers=len(ranked),
                featured_ids=featured,
                overflow_ids=overflow,
            )
        )
    academic_groups.sort(key=lambda g: (g.total_papers, len(g.featured_ids)), reverse=True)

    # Part 3: HF Weekly Top N (with explicit cross-reference deduplication against Part 2)
    hf_candidates = [p for p in papers if p.hf_upvotes > 0]
    hf_candidates.sort(
        key=lambda p: (
            p.hf_upvotes,
            p.jev_quality if p.jev_quality is not None else 0.5,
            p.hf_comments,
        ),
        reverse=True,
    )
    hf_highlights: list[HfHighlightItem] = []
    for rank, paper in enumerate(hf_candidates[: max(1, hf_top_n)], start=1):
        entity = covered_in_part2.get(paper.arxiv_id, "")
        hf_highlights.append(
            HfHighlightItem(
                rank=rank,
                arxiv_id=paper.arxiv_id,
                upvotes=paper.hf_upvotes,
                num_comments=paper.hf_comments,
                covered_in_part2=bool(entity),
                part2_entity=entity,
            )
        )

    _ = industry_rule_map, academic_rule_map  # kept explicit for readability
    return industry_groups, academic_groups, hf_highlights


def compute_weekly_stats(
    *,
    week_id: str,
    start_date: date,
    end_date: date,
    categories: list[str],
    papers: list[RadarPaper],
    historical_by_week: dict[str, list[RadarPaper]],
    ordered_prev_week_ids: list[str],
) -> WeeklyRadarStats:
    """Compute 100% deterministic L1 macro statistics and multi-week comparison series."""
    total = len(papers)
    new_v1 = sum(1 for p in papers if p.version <= 1)
    updated_v2 = total - new_v1
    code_count = sum(1 for p in papers if p.code_urls)
    model_count = sum(1 for p in papers if p.model_urls)
    hf_hits = sum(1 for p in papers if p.hf_upvotes > 0)
    industry_hits = sum(1 for p in papers if p.matched_industry_labs)
    academic_hits = sum(1 for p in papers if p.matched_academic_groups)

    prev_week_id = next((wid for wid in ordered_prev_week_ids if historical_by_week.get(wid)), None)
    prev_papers = historical_by_week.get(prev_week_id, []) if prev_week_id else []
    prev_total = len(prev_papers) if prev_week_id else None
    wow_delta: float | None = None
    if prev_total and prev_total > 0:
        wow_delta = round(((total - prev_total) / prev_total) * 100.0, 1)

    primary_counts = Counter(p.primary_category or "Unknown" for p in papers)
    pair_counts: Counter[tuple[str, str]] = Counter()
    for paper in papers:
        prim = paper.primary_category or ""
        for cat in paper.categories:
            if prim and cat and cat != prim:
                pair_counts[(prim, cat)] += 1
    cross_pairs = [
        CategoryPairStat(primary=a, secondary=b, count=cnt)
        for (a, b), cnt in pair_counts.most_common(12)
    ]

    venue_counts = Counter(p.accepted_venue for p in papers if p.accepted_venue)
    ptype_counts = Counter(p.paper_type for p in papers if p.paper_type)

    curr_tracks = Counter(p.track or "Other" for p in papers)
    prev_tracks = Counter(p.track or "Other" for p in prev_papers) if prev_papers else Counter()
    track_stats: list[TrackVolumeStat] = []
    for track_name, count in curr_tracks.most_common():
        prev_cnt = prev_tracks.get(track_name) if prev_week_id else None
        t_delta: float | None = None
        if prev_cnt is not None and prev_cnt > 0:
            t_delta = round(((count - prev_cnt) / prev_cnt) * 100.0, 1)
        track_stats.append(
            TrackVolumeStat(
                track=track_name,
                count=count,
                share_pct=round((count / total) * 100.0, 1) if total else 0.0,
                prev_week_count=prev_cnt,
                wow_delta_pct=t_delta,
            )
        )

    burst_terms = compute_burst_terms(papers, historical_by_week)

    # Historical series (oldest -> current) for trend plotting
    historical_weeks: list[dict[str, object]] = []
    for wid in reversed(ordered_prev_week_ids):
        hist_papers = historical_by_week.get(wid)
        if not hist_papers:
            continue
        hist_track_counts = dict(Counter(p.track or "Other" for p in hist_papers))
        historical_weeks.append(
            {
                "week_id": wid,
                "total": len(hist_papers),
                "tracks": hist_track_counts,
            }
        )
    historical_weeks.append(
        {
            "week_id": week_id,
            "total": total,
            "tracks": dict(curr_tracks),
        }
    )

    return WeeklyRadarStats(
        week_id=week_id,
        start_date=start_date,
        end_date=end_date,
        categories=categories,
        total_papers=total,
        new_v1_count=new_v1,
        updated_v2_count=updated_v2,
        prev_week_id=prev_week_id,
        prev_week_total=prev_total,
        wow_delta_pct=wow_delta,
        code_paper_count=code_count,
        code_rate_pct=round((code_count / total) * 100.0, 1) if total else 0.0,
        model_paper_count=model_count,
        hf_hit_count=hf_hits,
        industry_lab_hit_count=industry_hits,
        academic_group_hit_count=academic_hits,
        primary_category_counts=dict(primary_counts.most_common()),
        cross_category_pairs=cross_pairs,
        accepted_venue_counts=dict(venue_counts.most_common(10)),
        paper_type_counts=dict(ptype_counts.most_common()),
        track_stats=track_stats,
        burst_terms=burst_terms,
        historical_weeks=historical_weeks,
    )


def build_weekly_analysis(
    *,
    week_id: str,
    start_date: date,
    end_date: date,
    categories: list[str],
    papers: list[RadarPaper],
    watchlist: RadarWatchlist,
    historical_by_week: dict[str, list[RadarPaper]],
    ordered_prev_week_ids: list[str],
    jev_evaluated_count: int = 0,
    html_verified_count: int = 0,
    settings: Settings | None = None,
    use_cached_embeddings: bool = True,
) -> tuple[list[RadarPaper], WeeklyRadarAnalysis]:
    """Run full deterministic stats + clustering + Part 2/3 selection and package WeeklyRadarAnalysis."""
    settings = settings or get_settings()
    papers = assign_deterministic_tracks(papers, watchlist)
    papers = [p.model_copy(update={"composite_score": compute_composite_score(p)}) for p in papers]
    papers, clusters = cluster_weekly_papers(
        papers,
        settings=settings,
        use_cached_embeddings=use_cached_embeddings,
    )
    stats = compute_weekly_stats(
        week_id=week_id,
        start_date=start_date,
        end_date=end_date,
        categories=categories,
        papers=papers,
        historical_by_week=historical_by_week,
        ordered_prev_week_ids=ordered_prev_week_ids,
    )
    industry_groups, academic_groups, hf_highlights = build_part2_and_part3_selections(
        papers,
        watchlist,
        max_papers_per_lab=settings.radar_max_papers_per_lab,
        hf_top_n=settings.radar_hf_top_n,
    )
    analysis = WeeklyRadarAnalysis(
        week_id=week_id,
        stats=stats,
        clusters=clusters,
        industry_groups=industry_groups,
        academic_groups=academic_groups,
        hf_highlights=hf_highlights,
        jev_evaluated_count=jev_evaluated_count,
        html_verified_count=html_verified_count,
    )
    return papers, analysis


def spotlight_arxiv_ids(analysis: WeeklyRadarAnalysis) -> list[str]:
    """Return ordered unique arXiv IDs that will be featured with detailed briefs in the report."""
    ordered: list[str] = []
    seen: set[str] = set()
    for group in [*analysis.industry_groups, *analysis.academic_groups]:
        for arxiv_id in group.featured_ids:
            if arxiv_id not in seen:
                seen.add(arxiv_id)
                ordered.append(arxiv_id)
    for item in analysis.hf_highlights:
        if not item.covered_in_part2 and item.arxiv_id not in seen:
            seen.add(item.arxiv_id)
            ordered.append(item.arxiv_id)
    return ordered
