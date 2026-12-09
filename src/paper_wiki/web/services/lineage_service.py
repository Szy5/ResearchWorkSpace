from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import json
import logging
import math
from pathlib import Path
import re
from threading import Lock
from typing import Any

import networkx as nx

from paper_wiki.core.config import Settings
from paper_wiki.web.schemas.lineage import (
    ClusterFoundationBrief,
    ClusterGraphEdge,
    ClusterGraphNode,
    ClusterGraphResponse,
    ClusterPaperItem,
    ClustersResponse,
    EgoGraphEdge,
    EgoGraphNode,
    FoundationPaperItem,
    FoundationsResponse,
    LineagePaperRef,
    PaperEgoGraphResponse,
    PaperLineageResponse,
    RelatedLibraryPaper,
    ResearchCluster,
    SharedPriorWorkBrief,
    UpstreamPriorWork,
)

logger = logging.getLogger(__name__)

_ARXIV_MODERN_RE = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?$", re.IGNORECASE)
_ARXIV_LEGACY_RE = re.compile(r"([a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?$", re.IGNORECASE)


def clean_arxiv_id(raw: str | None) -> str | None:
    """Extract a canonical versionless arXiv ID or return None for invalid/placeholder strings."""
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    text = re.sub(r"^https?://(?:www\.)?arxiv\.org/(?:abs|pdf)/", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^arXiv[-:\s]+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\.pdf(?:[?#].*)?$", "", text, flags=re.IGNORECASE)
    text = re.split(r"[?#\s]", text, maxsplit=1)[0].strip()
    if not text:
        return None
    m = _ARXIV_MODERN_RE.fullmatch(text)
    if m:
        return m.group(1)
    m = _ARXIV_LEGACY_RE.fullmatch(text)
    if m:
        return m.group(1).lower()
    return None


def normalize_title(title: str | None) -> str:
    """Normalize a paper title to lowercase alphanumeric characters for fuzzy exact matching."""
    if not title:
        return ""
    return "".join(ch.lower() for ch in str(title) if ch.isalnum())


def _short_paper_label(title: str, max_len: int = 24) -> str:
    """Extract a crisp display label (preferring short acronym prefix before colon)."""
    cleaned = " ".join((title or "").split())
    if not cleaned:
        return "Untitled"
    if ":" in cleaned:
        prefix = cleaned.split(":", 1)[0].strip()
        if 2 <= len(prefix) <= max_len:
            return prefix
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


@dataclass
class _LibraryPaperRecord:
    slug: str
    title: str
    year: int | None
    arxiv_id: str | None
    norm_title: str
    primary_pattern: str
    raw_prior_works: list[dict[str, Any]] = field(default_factory=list)
    ref_arxiv_by_title: dict[str, str] = field(default_factory=dict)


@dataclass
class _CanonicalEntity:
    key: str
    title: str
    authors: str = ""
    year: int | None = None
    arxiv_id: str | None = None
    in_library: bool = False
    library_slug: str | None = None
    cited_by: list[LineagePaperRef] = field(default_factory=list)
    roles: Counter[str] = field(default_factory=Counter)


@dataclass
class _LineageIndex:
    fingerprint: tuple[tuple[str, int, int, int], ...]
    papers: dict[str, _LibraryPaperRecord]
    entities: dict[str, _CanonicalEntity]
    upstream_by_slug: dict[str, list[tuple[str, dict[str, Any]]]]
    downstream_by_slug: dict[str, list[LineagePaperRef]]
    citation_graph: nx.DiGraph
    pagerank_scores: dict[str, float]
    total_relations: int


class LiveLineageService:
    """Zero-server in-memory NetworkX lineage graph built directly from artifacts/."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = Lock()
        self._cached: _LineageIndex | None = None

    def _compute_fingerprint(self, artifacts_dir: Path) -> tuple[tuple[str, int, int, int], ...]:
        if not artifacts_dir.is_dir():
            return ()
        rows: list[tuple[str, int, int, int]] = []
        for entry in sorted(artifacts_dir.iterdir(), key=lambda p: p.name):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            manifest = entry / "manifest.json"
            if not manifest.is_file():
                continue
            pw = entry / "prior_works.json"
            sp = entry / "sci_pattern.json"
            rows.append(
                (
                    entry.name,
                    manifest.stat().st_mtime_ns,
                    pw.stat().st_mtime_ns if pw.is_file() else 0,
                    sp.stat().st_mtime_ns if sp.is_file() else 0,
                )
            )
        return tuple(rows)

    def _load_json_safe(self, path: Path) -> Any:
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.debug("Skipping unreadable JSON %s: %s", path, exc)
            return None

    def _build_index(self, artifacts_dir: Path, fingerprint: tuple[tuple[str, int, int, int], ...]) -> _LineageIndex:
        papers: dict[str, _LibraryPaperRecord] = {}
        lib_by_arxiv: dict[str, str] = {}
        lib_by_title: dict[str, str] = {}
        known_arxiv_by_title: dict[str, str] = {}

        # Pass 1: Load all library papers and collect known title -> arxiv_id mappings
        for slug, _, _, _ in fingerprint:
            paper_dir = artifacts_dir / slug
            manifest_data = self._load_json_safe(paper_dir / "manifest.json")
            if not isinstance(manifest_data, dict):
                continue
            paper_meta = manifest_data.get("paper") if isinstance(manifest_data.get("paper"), dict) else {}
            title = str(paper_meta.get("title") or slug).strip()
            year_raw = paper_meta.get("year")
            year = int(year_raw) if isinstance(year_raw, int) else None
            arxiv_id = clean_arxiv_id(paper_meta.get("arxiv_id")) or clean_arxiv_id(slug)
            nt = normalize_title(title)

            sp_data = self._load_json_safe(paper_dir / "sci_pattern.json")
            primary_pattern = ""
            if isinstance(sp_data, dict):
                primary_pattern = str(
                    sp_data.get("primary_pattern_name") or sp_data.get("primary_pattern") or ""
                ).strip()

            pw_data = self._load_json_safe(paper_dir / "prior_works.json")
            raw_prior_works: list[dict[str, Any]] = []
            if isinstance(pw_data, dict) and isinstance(pw_data.get("prior_works"), list):
                raw_prior_works = [item for item in pw_data["prior_works"] if isinstance(item, dict)]

            ref_arxiv_by_title: dict[str, str] = {}
            refs_data = self._load_json_safe(paper_dir / "assets" / "references.json")
            ref_items = (
                refs_data
                if isinstance(refs_data, list)
                else (refs_data.get("references") if isinstance(refs_data, dict) else [])
            )
            if isinstance(ref_items, list):
                for ref in ref_items:
                    if not isinstance(ref, dict):
                        continue
                    ref_aid = clean_arxiv_id(ref.get("arxiv_id")) or clean_arxiv_id(ref.get("url"))
                    ref_nt = normalize_title(ref.get("title"))
                    if ref_aid and ref_nt:
                        ref_arxiv_by_title.setdefault(ref_nt, ref_aid)
                        known_arxiv_by_title.setdefault(ref_nt, ref_aid)

            record = _LibraryPaperRecord(
                slug=slug,
                title=title,
                year=year,
                arxiv_id=arxiv_id,
                norm_title=nt,
                primary_pattern=primary_pattern,
                raw_prior_works=raw_prior_works,
                ref_arxiv_by_title=ref_arxiv_by_title,
            )
            papers[slug] = record
            if arxiv_id:
                lib_by_arxiv[arxiv_id] = slug
                if nt:
                    known_arxiv_by_title.setdefault(nt, arxiv_id)
            if nt:
                lib_by_title[nt] = slug

            for pw in raw_prior_works:
                pw_aid = clean_arxiv_id(pw.get("arxiv_id"))
                pw_nt = normalize_title(pw.get("title"))
                if pw_aid and pw_nt:
                    known_arxiv_by_title.setdefault(pw_nt, pw_aid)

        # Pass 2: Canonicalize prior work edges and construct NetworkX DiGraph
        entities: dict[str, _CanonicalEntity] = {}
        upstream_by_slug: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
        downstream_by_slug: dict[str, list[LineagePaperRef]] = defaultdict(list)
        citation_graph = nx.DiGraph()
        total_relations = 0

        for slug, record in papers.items():
            citation_graph.add_node(
                f"lib:{slug}",
                in_library=True,
                slug=slug,
                title=record.title,
                year=record.year,
                arxiv_id=record.arxiv_id,
            )

        for slug, record in papers.items():
            seen_keys_for_paper: set[str] = set()
            src_node = f"lib:{slug}"
            for pw in record.raw_prior_works:
                raw_title = str(pw.get("title") or "").strip()
                nt = normalize_title(raw_title)
                aid = (
                    clean_arxiv_id(pw.get("arxiv_id"))
                    or (record.ref_arxiv_by_title.get(nt) if nt else None)
                    or (known_arxiv_by_title.get(nt) if nt else None)
                )
                target_slug = (lib_by_arxiv.get(aid) if aid else None) or (lib_by_title.get(nt) if nt else None)
                if target_slug == slug:
                    continue

                if target_slug and target_slug in papers:
                    target_paper = papers[target_slug]
                    aid = aid or target_paper.arxiv_id
                    key = f"arxiv:{aid}" if aid else f"slug:{target_slug}"
                    display_title = target_paper.title
                    dst_node = f"lib:{target_slug}"
                elif aid:
                    key = f"arxiv:{aid}"
                    display_title = raw_title or aid
                    dst_node = key
                elif nt and len(nt) >= 4:
                    key = f"title:{nt}"
                    display_title = raw_title
                    dst_node = key
                else:
                    continue

                role = str(pw.get("role") or "").strip()
                rel_sentence = str(pw.get("relationship_sentence") or "").strip()
                authors = str(pw.get("authors") or "").strip()
                pw_year_raw = pw.get("year")
                pw_year = int(pw_year_raw) if isinstance(pw_year_raw, int) else None

                upstream_by_slug[slug].append(
                    (
                        key,
                        {
                            "title": raw_title or display_title,
                            "authors": authors,
                            "year": pw_year,
                            "arxiv_id": aid,
                            "role": role,
                            "relationship_sentence": rel_sentence,
                        },
                    )
                )

                if key in seen_keys_for_paper:
                    continue
                seen_keys_for_paper.add(key)
                total_relations += 1

                entity = entities.get(key)
                if entity is None:
                    entity = _CanonicalEntity(
                        key=key,
                        title=display_title,
                        authors=authors,
                        year=pw_year,
                        arxiv_id=aid,
                        in_library=bool(target_slug),
                        library_slug=target_slug,
                    )
                    entities[key] = entity
                else:
                    if not entity.authors and authors:
                        entity.authors = authors
                    if entity.year is None and pw_year is not None:
                        entity.year = pw_year
                    if not entity.arxiv_id and aid:
                        entity.arxiv_id = aid
                    if not entity.in_library and target_slug:
                        entity.in_library = True
                        entity.library_slug = target_slug
                    if len(display_title) > len(entity.title) and not entity.in_library:
                        entity.title = display_title

                if dst_node not in citation_graph:
                    citation_graph.add_node(
                        dst_node,
                        in_library=bool(target_slug),
                        slug=target_slug,
                        title=entity.title,
                        year=entity.year,
                        arxiv_id=entity.arxiv_id,
                    )
                citation_graph.add_edge(
                    src_node,
                    dst_node,
                    key=key,
                    role=role,
                    relationship_sentence=rel_sentence,
                )

                citing_ref = LineagePaperRef(
                    slug=slug,
                    title=record.title,
                    year=record.year,
                    role=role,
                    relationship_sentence=rel_sentence,
                )
                entity.cited_by.append(citing_ref)
                if role:
                    entity.roles[role] += 1

                if target_slug:
                    downstream_by_slug[target_slug].append(citing_ref)

        # Compute PageRank authority on citation_graph (flows citing -> cited)
        pagerank_scores: dict[str, float] = {}
        if citation_graph.number_of_edges() > 0:
            try:
                raw_pr = nx.pagerank(citation_graph, alpha=0.85)
                max_pr = max(raw_pr.values()) if raw_pr else 1.0
                scale = 100.0 / max_pr if max_pr > 0 else 1.0
                for key, entity in entities.items():
                    node_id = f"lib:{entity.library_slug}" if entity.library_slug else key
                    pagerank_scores[key] = round(raw_pr.get(node_id, 0.0) * scale, 1)
            except Exception as exc:
                logger.debug("NetworkX pagerank fallback: %s", exc)

        return _LineageIndex(
            fingerprint=fingerprint,
            papers=papers,
            entities=entities,
            upstream_by_slug=dict(upstream_by_slug),
            downstream_by_slug=dict(downstream_by_slug),
            citation_graph=citation_graph,
            pagerank_scores=pagerank_scores,
            total_relations=total_relations,
        )

    def _get_index(self) -> _LineageIndex:
        artifacts_dir = self.settings.resolved_artifacts_dir()
        fingerprint = self._compute_fingerprint(artifacts_dir)
        with self._lock:
            if self._cached is not None and self._cached.fingerprint == fingerprint:
                return self._cached
            idx = self._build_index(artifacts_dir, fingerprint)
            self._cached = idx
            return idx

    def get_paper_lineage(self, slug: str, *, max_related: int = 8) -> PaperLineageResponse | None:
        idx = self._get_index()
        record = idx.papers.get(slug)
        if record is None:
            return None

        upstream_items: list[UpstreamPriorWork] = []
        shared_by_other: dict[str, list[SharedPriorWorkBrief]] = defaultdict(list)
        seen_shared_pairs: set[tuple[str, str]] = set()

        for key, raw in idx.upstream_by_slug.get(slug, []):
            entity = idx.entities.get(key)
            also_cited_by = (
                [ref for ref in entity.cited_by if ref.slug != slug]
                if entity is not None
                else []
            )
            also_cited_by.sort(key=lambda r: (r.year or 0, r.title), reverse=True)

            upstream_items.append(
                UpstreamPriorWork(
                    key=key,
                    title=raw["title"],
                    authors=raw["authors"] or (entity.authors if entity else ""),
                    year=raw["year"] if raw["year"] is not None else (entity.year if entity else None),
                    arxiv_id=raw["arxiv_id"] or (entity.arxiv_id if entity else None),
                    role=raw["role"],
                    relationship_sentence=raw["relationship_sentence"],
                    in_library=entity.in_library if entity else False,
                    library_slug=entity.library_slug if entity else None,
                    also_cited_by=also_cited_by,
                )
            )

            if entity is not None:
                brief = SharedPriorWorkBrief(
                    key=entity.key,
                    title=entity.title,
                    arxiv_id=entity.arxiv_id,
                    in_library=entity.in_library,
                    library_slug=entity.library_slug,
                )
                for other_ref in also_cited_by:
                    pair = (other_ref.slug, entity.key)
                    if pair in seen_shared_pairs:
                        continue
                    seen_shared_pairs.add(pair)
                    shared_by_other[other_ref.slug].append(brief)

        downstream = sorted(
            idx.downstream_by_slug.get(slug, []),
            key=lambda r: (r.year or 0, r.title),
            reverse=True,
        )

        related: list[RelatedLibraryPaper] = []
        for other_slug, shared_list in shared_by_other.items():
            other = idx.papers.get(other_slug)
            if other is None:
                continue
            related.append(
                RelatedLibraryPaper(
                    slug=other.slug,
                    title=other.title,
                    year=other.year,
                    primary_pattern=other.primary_pattern,
                    shared_count=len(shared_list),
                    shared_prior_works=shared_list,
                )
            )
        related.sort(key=lambda r: (r.shared_count, r.year or 0, r.title), reverse=True)

        return PaperLineageResponse(
            slug=record.slug,
            title=record.title,
            upstream=upstream_items,
            downstream=downstream,
            related=related[:max_related],
        )

    def get_foundations(
        self,
        *,
        limit: int = 50,
        only_unread: bool = True,
        min_citations: int = 2,
    ) -> FoundationsResponse:
        idx = self._get_index()
        candidates: list[FoundationPaperItem] = []
        for entity in idx.entities.values():
            cited_count = len(entity.cited_by)
            if cited_count < min_citations:
                continue
            if only_unread and entity.in_library:
                continue
            citing = sorted(
                entity.cited_by,
                key=lambda r: (r.year or 0, r.title),
                reverse=True,
            )
            candidates.append(
                FoundationPaperItem(
                    key=entity.key,
                    title=entity.title,
                    authors=entity.authors,
                    year=entity.year,
                    arxiv_id=entity.arxiv_id,
                    in_library=entity.in_library,
                    library_slug=entity.library_slug,
                    cited_count=cited_count,
                    authority_score=idx.pagerank_scores.get(entity.key, 0.0),
                    roles=dict(entity.roles.most_common()),
                    citing_papers=citing,
                )
            )

        candidates.sort(
            key=lambda item: (
                item.cited_count,
                item.authority_score,
                1 if item.arxiv_id else 0,
                item.year or 0,
                item.title,
            ),
            reverse=True,
        )
        return FoundationsResponse(
            total_papers=len(idx.papers),
            total_relations=idx.total_relations,
            total_foundations=len(candidates),
            foundations=candidates[:limit],
        )

    def get_clusters(self, *, min_cluster_size: int = 2) -> ClustersResponse:
        """Use NetworkX community detection on co-citation + direct citation projection to group library papers."""
        idx = self._get_index()
        proj = nx.Graph()

        # Add weighted edges between library papers that directly cite each other
        for target_slug, citing_refs in idx.downstream_by_slug.items():
            for ref in citing_refs:
                if ref.slug == target_slug:
                    continue
                prev = proj[ref.slug][target_slug]["weight"] if proj.has_edge(ref.slug, target_slug) else 0.0
                proj.add_edge(ref.slug, target_slug, weight=prev + 3.0)

        # Add IDF-weighted co-citation edges between library papers sharing foundational prior works
        for entity in idx.entities.values():
            slugs = sorted({ref.slug for ref in entity.cited_by})
            if len(slugs) < 2:
                continue
            # Rare specific foundations carry higher clustering signal than ubiquitous ones
            edge_weight = 1.0 / math.log2(2.0 + len(slugs))
            for i in range(len(slugs)):
                for j in range(i + 1, len(slugs)):
                    u, v = slugs[i], slugs[j]
                    prev = proj[u][v]["weight"] if proj.has_edge(u, v) else 0.0
                    proj.add_edge(u, v, weight=prev + edge_weight)

        clusters: list[ResearchCluster] = []
        clustered_slugs: set[str] = set()

        if proj.number_of_edges() > 0:
            raw_communities = nx.community.greedy_modularity_communities(proj, weight="weight")
            valid_comms = [sorted(c) for c in raw_communities if len(c) >= min_cluster_size]
            valid_comms.sort(key=len, reverse=True)

            for cid, member_slugs in enumerate(valid_comms, start=1):
                member_set = set(member_slugs)
                clustered_slugs.update(member_set)

                # Rank foundations most characteristic of this cluster
                foundation_counts: Counter[str] = Counter()
                for s in member_slugs:
                    for key, _ in idx.upstream_by_slug.get(s, []):
                        foundation_counts[key] += 1

                top_foundations: list[ClusterFoundationBrief] = []
                for fkey, cnt in foundation_counts.most_common(6):
                    ent = idx.entities.get(fkey)
                    if ent is None or cnt < 2:
                        continue
                    top_foundations.append(
                        ClusterFoundationBrief(
                            key=ent.key,
                            title=ent.title,
                            arxiv_id=ent.arxiv_id,
                            in_library=ent.in_library,
                            library_slug=ent.library_slug,
                            cited_count=cnt,
                        )
                    )
                    if len(top_foundations) >= 4:
                        break

                if top_foundations:
                    label_parts = [_short_paper_label(f.title, max_len=20) for f in top_foundations[:2]]
                    label = " · ".join(label_parts) + " 脉络"
                else:
                    # Fallback to highest-degree member paper label
                    lead_slug = max(member_slugs, key=lambda s: proj.degree(s))
                    label = _short_paper_label(idx.papers[lead_slug].title, max_len=24) + " 方向"

                member_items: list[ClusterPaperItem] = []
                for s in member_slugs:
                    rec = idx.papers.get(s)
                    if rec is None:
                        continue
                    in_cluster_deg = sum(1 for nbr in proj.neighbors(s) if nbr in member_set)
                    member_items.append(
                        ClusterPaperItem(
                            slug=rec.slug,
                            title=rec.title,
                            year=rec.year,
                            primary_pattern=rec.primary_pattern,
                            connection_count=in_cluster_deg,
                        )
                    )
                member_items.sort(key=lambda p: (p.connection_count, p.year or 0, p.title), reverse=True)

                clusters.append(
                    ResearchCluster(
                        cluster_id=cid,
                        label=label,
                        paper_count=len(member_items),
                        top_foundations=top_foundations,
                        papers=member_items,
                    )
                )

        total = len(idx.papers)
        return ClustersResponse(
            total_papers=total,
            clustered_papers=len(clustered_slugs),
            unclustered_count=max(0, total - len(clustered_slugs)),
            clusters=clusters,
        )

    def get_ego_graph(self, slug: str, *, max_peers: int = 4) -> PaperEgoGraphResponse | None:
        """Build a focused 2-hop ego graph centered on one paper (upstream -> center -> downstream/peers)."""
        lineage = self.get_paper_lineage(slug, max_related=max_peers)
        if lineage is None:
            return None
        idx = self._get_index()
        center_rec = idx.papers[slug]
        center_id = f"lib:{slug}"

        nodes: dict[str, EgoGraphNode] = {
            center_id: EgoGraphNode(
                id=center_id,
                label=_short_paper_label(center_rec.title, max_len=22),
                title=center_rec.title,
                kind="center",
                year=center_rec.year,
                arxiv_id=center_rec.arxiv_id,
                slug=slug,
                in_library=True,
            )
        }
        edges: list[EgoGraphEdge] = []
        upstream_node_by_key: dict[str, str] = {}

        # Upstream prior works (left column)
        for up in lineage.upstream[:7]:
            nid = f"lib:{up.library_slug}" if up.library_slug else up.key
            upstream_node_by_key[up.key] = nid
            if nid not in nodes:
                ent = idx.entities.get(up.key)
                nodes[nid] = EgoGraphNode(
                    id=nid,
                    label=_short_paper_label(up.title, max_len=22),
                    title=up.title,
                    kind="upstream",
                    year=up.year,
                    arxiv_id=up.arxiv_id,
                    slug=up.library_slug,
                    in_library=up.in_library,
                    role=up.role,
                    cited_count=len(ent.cited_by) if ent else 1,
                )
            edges.append(
                EgoGraphEdge(
                    source=nid,
                    target=center_id,
                    kind="cites",
                    role=up.role,
                    label=up.role,
                )
            )

        # Downstream library papers citing center (right column)
        for down in lineage.downstream[:4]:
            nid = f"lib:{down.slug}"
            if nid not in nodes:
                nodes[nid] = EgoGraphNode(
                    id=nid,
                    label=_short_paper_label(down.title, max_len=22),
                    title=down.title,
                    kind="downstream",
                    year=down.year,
                    slug=down.slug,
                    in_library=True,
                    role=down.role,
                )
            edges.append(
                EgoGraphEdge(
                    source=center_id,
                    target=nid,
                    kind="cites",
                    role=down.role,
                    label=down.role,
                )
            )

        # Peer library papers sharing foundational prior works (right column)
        for peer in lineage.related[:max_peers]:
            nid = f"lib:{peer.slug}"
            if nid in nodes:
                continue
            nodes[nid] = EgoGraphNode(
                id=nid,
                label=_short_paper_label(peer.title, max_len=22),
                title=peer.title,
                kind="peer",
                year=peer.year,
                slug=peer.slug,
                in_library=True,
                role=f"共引 {peer.shared_count} 篇",
            )
            edges.append(
                EgoGraphEdge(
                    source=center_id,
                    target=nid,
                    kind="co_cited",
                    label=f"共引 {peer.shared_count} 篇",
                )
            )

        return PaperEgoGraphResponse(
            slug=slug,
            title=center_rec.title,
            nodes=list(nodes.values()),
            edges=edges,
        )

    def get_cluster_graph(
        self,
        cluster_id: int,
        *,
        min_cluster_size: int = 2,
        max_external_foundations: int = 8,
    ) -> ClusterGraphResponse | None:
        """Build a chronological directed timeline graph (foundation -> citing paper) for one research cluster."""
        clusters_res = self.get_clusters(min_cluster_size=min_cluster_size)
        cluster = next((c for c in clusters_res.clusters if c.cluster_id == cluster_id), None)
        if cluster is None:
            return None

        idx = self._get_index()
        member_slugs = [p.slug for p in cluster.papers]
        member_set = set(member_slugs)

        # Count shared external foundations cited within this cluster
        ext_counts: Counter[str] = Counter()
        for s in member_slugs:
            for fkey, _ in idx.upstream_by_slug.get(s, []):
                ent = idx.entities.get(fkey)
                if ent is None or (ent.in_library and ent.library_slug in member_set):
                    continue
                ext_counts[fkey] += 1

        # Keep shared external foundations (cited >= 2 times in cluster; fallback to >= 1 if sparse)
        selected_ext_keys = [k for k, cnt in ext_counts.most_common(max_external_foundations) if cnt >= 2]
        if not selected_ext_keys:
            selected_ext_keys = [k for k, _ in ext_counts.most_common(min(5, max_external_foundations))]
        selected_ext_set = set(selected_ext_keys)

        nodes: dict[str, ClusterGraphNode] = {}
        edges: list[ClusterGraphEdge] = []
        seen_edges: set[tuple[str, str]] = set()

        # Add library paper nodes belonging to the cluster
        for s in member_slugs:
            rec = idx.papers.get(s)
            if rec is None:
                continue
            nid = f"lib:{s}"
            in_cited = len(idx.downstream_by_slug.get(s, []))
            ent_key = f"arxiv:{rec.arxiv_id}" if rec.arxiv_id else f"slug:{s}"
            nodes[nid] = ClusterGraphNode(
                id=nid,
                label=_short_paper_label(rec.title, max_len=24),
                title=rec.title,
                year=rec.year,
                arxiv_id=rec.arxiv_id,
                slug=s,
                in_library=True,
                primary_pattern=rec.primary_pattern,
                cited_count=in_cited,
                authority_score=idx.pagerank_scores.get(ent_key, 0.0),
            )

        # Add shared foundation nodes (external or in-library outside cluster)
        for fkey in selected_ext_keys:
            ent = idx.entities.get(fkey)
            if ent is None:
                continue
            nid = f"lib:{ent.library_slug}" if ent.library_slug else fkey
            if nid not in nodes:
                nodes[nid] = ClusterGraphNode(
                    id=nid,
                    label=_short_paper_label(ent.title, max_len=24),
                    title=ent.title,
                    year=ent.year,
                    arxiv_id=ent.arxiv_id,
                    slug=ent.library_slug,
                    in_library=ent.in_library,
                    cited_count=len(ent.cited_by),
                    authority_score=idx.pagerank_scores.get(fkey, 0.0),
                )

        # Add chronological edges: source = prior work (earlier) -> target = citing paper (newer)
        for s in member_slugs:
            target_id = f"lib:{s}"
            for fkey, raw in idx.upstream_by_slug.get(s, []):
                ent = idx.entities.get(fkey)
                if ent is None:
                    continue
                if ent.in_library and ent.library_slug in member_set:
                    source_id = f"lib:{ent.library_slug}"
                elif fkey in selected_ext_set:
                    source_id = f"lib:{ent.library_slug}" if ent.library_slug else fkey
                else:
                    continue
                if source_id == target_id or (source_id, target_id) in seen_edges:
                    continue
                seen_edges.add((source_id, target_id))
                edges.append(
                    ClusterGraphEdge(
                        source=source_id,
                        target=target_id,
                        role=raw.get("role", ""),
                        relationship_sentence=raw.get("relationship_sentence", ""),
                    )
                )

        return ClusterGraphResponse(
            cluster_id=cluster.cluster_id,
            label=cluster.label,
            paper_count=cluster.paper_count,
            nodes=list(nodes.values()),
            edges=edges,
        )
