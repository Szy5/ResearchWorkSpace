from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
import difflib
import json
import logging
from pathlib import Path
import re
import time
from typing import Iterable
import xml.etree.ElementTree as ET

import requests

from paper_wiki.assets.models import ReferenceEntry
from paper_wiki.core.config import Settings
from paper_wiki.core.models import PriorWorkEntry, PriorWorksDoc
from paper_wiki.discovery import search as discovery_search
from paper_wiki.discovery.models import SearchCandidate
from paper_wiki.ingestion.generators.prior_works_generator import (
    _format_ref_authors,
    extract_reference_entries,
    match_reference_entry,
)
from paper_wiki.web.services.lineage_service import clean_arxiv_id

logger = logging.getLogger(__name__)

_TITLE_MATCH_THRESHOLD = 0.82
_ID_VERIFY_TITLE_THRESHOLD = 0.58
_ARXIV_FOUNDING_YEAR = 1991
_ARXIV_QUERY_URL = "https://export.arxiv.org/api/query"
_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


@dataclass
class RepairStats:
    papers_scanned: int = 0
    papers_modified: int = 0
    entries_scanned: int = 0
    dirty_ids_cleaned: int = 0
    ref_aligned: int = 0
    ids_verified: int = 0
    hallucinated_ids_caught: int = 0
    titles_canonicalized: int = 0
    ids_backfilled: int = 0
    samples: list[str] = field(default_factory=list)


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _title_similarity(a: str, b: str) -> float:
    na, nb = _normalize(a), _normalize(b)
    if not na or not nb:
        return 0.0
    seq = difflib.SequenceMatcher(None, na, nb).ratio()
    toks_a = set(na.split())
    toks_b = set(nb.split())
    if not toks_a or not toks_b:
        return seq
    overlap = len(toks_a & toks_b) / max(len(toks_a), len(toks_b))
    # Containment score helps when one title drops/adds a short subtitle or acronym prefix.
    smaller = min(len(toks_a), len(toks_b))
    containment = (len(toks_a & toks_b) / smaller) if smaller >= 3 else 0.0
    return max(seq, overlap, 0.85 * containment)


def _titles_match_for_id_verification(
    entry_title: str,
    official_title: str,
    official_abstract: str = "",
) -> bool:
    """Slightly more permissive check when an arXiv ID was already provided."""
    na, nb = _normalize(entry_title), _normalize(official_title)
    if not na or not nb:
        return False
    if na == nb:
        return True
    sim = _title_similarity(entry_title, official_title)
    if sim >= _ID_VERIFY_TITLE_THRESHOLD:
        return True
    # Acronym prefix before colon (e.g., "ReAct: ...", "LLaVA: ...", "GraphRAG: ...")
    ac_a = _normalize(entry_title.split(":", 1)[0])
    ac_b = _normalize(official_title.split(":", 1)[0])
    if ac_a and ac_b and len(ac_a) >= 4 and (ac_a == ac_b or ac_a in nb.split() or ac_b in na.split()):
        toks_a = set(na.split())
        toks_b = set(nb.split())
        if len(toks_a & toks_b) >= 2:
            return True
    # Famous nickname check: if the pre-colon acronym (e.g. "llava", "graphrag", "subgraphrag")
    # appears verbatim in the official arXiv abstract, this is a true ID with a colloquial title.
    if official_abstract and ac_a and len(ac_a) >= 4 and " " not in ac_a:
        norm_abs = _normalize(official_abstract)
        if ac_a in norm_abs.split() or (ac_a.endswith("rag") and f"{ac_a[:-3]} rag" in norm_abs):
            return True
    # High token containment in official abstract (e.g., InstructGPT / RLHF paper)
    if official_abstract:
        toks_a = {t for t in na.split() if len(t) >= 4}
        toks_abs = set(_normalize(f"{official_title} {official_abstract}").split())
        if len(toks_a) >= 3 and len(toks_a & toks_abs) / len(toks_a) >= 0.85 and len(set(na.split()) & set(nb.split())) >= 2:
            return True
    return False


def batch_fetch_arxiv_by_ids(
    arxiv_ids: Iterable[str],
    *,
    timeout: float = 20.0,
    batch_size: int = 35,
) -> dict[str, SearchCandidate]:
    """Fetch authoritative metadata for multiple arXiv IDs in batched HTTP requests."""
    unique_ids: list[str] = []
    seen: set[str] = set()
    for raw in arxiv_ids:
        cid = clean_arxiv_id(raw)
        if cid and cid not in seen:
            seen.add(cid)
            unique_ids.append(cid)
    if not unique_ids:
        return {}

    results: dict[str, SearchCandidate] = {}
    for start in range(0, len(unique_ids), batch_size):
        chunk = unique_ids[start : start + batch_size]
        root: ET.Element | None = None
        for attempt in range(3):
            try:
                resp = requests.get(
                    _ARXIV_QUERY_URL,
                    params={"id_list": ",".join(chunk), "max_results": len(chunk)},
                    timeout=timeout,
                    headers={"User-Agent": "PaperLens/1.0"},
                )
                resp.raise_for_status()
                root = ET.fromstring(resp.text)
                break
            except Exception as exc:  # noqa: BLE001
                if attempt == 2:
                    logger.warning("批量核验 arXiv ID 失败（批次 %d）：%s", start // batch_size + 1, exc)
                else:
                    time.sleep(0.8 * (attempt + 1))
        if root is None:
            continue

        for entry_el in root.findall("atom:entry", _ATOM_NS):
            id_text = (entry_el.findtext("atom:id", default="", namespaces=_ATOM_NS) or "").strip()
            cid = clean_arxiv_id(id_text)
            title = " ".join((entry_el.findtext("atom:title", default="", namespaces=_ATOM_NS) or "").split())
            if not cid or not title or title.lower() == "error":
                continue
            authors = [
                " ".join((a.findtext("atom:name", default="", namespaces=_ATOM_NS) or "").split())
                for a in entry_el.findall("atom:author", _ATOM_NS)
            ]
            authors = [a for a in authors if a]
            published = (entry_el.findtext("atom:published", default="", namespaces=_ATOM_NS) or "").strip()
            year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
            abstract = " ".join((entry_el.findtext("atom:summary", default="", namespaces=_ATOM_NS) or "").split())
            results[cid] = SearchCandidate(
                title=title,
                authors=authors,
                year=year,
                abstract=abstract,
                arxiv_id=cid,
                url=f"https://arxiv.org/abs/{cid}",
                source="arxiv",
            )
    return results


def _lookup_openalex_by_title(title: str, *, timeout: float = 10.0) -> SearchCandidate | None:
    """Fast free fallback via OpenAlex to resolve official title/year/authors and arXiv ID."""
    try:
        resp = requests.get(
            "https://api.openalex.org/works",
            params={"search": title, "per-page": 3},
            timeout=timeout,
            headers={"User-Agent": "PaperLens/1.0 (mailto:research@paperlens.local)"},
        )
        resp.raise_for_status()
        rows = resp.json().get("results") or []
    except Exception as exc:  # noqa: BLE001
        logger.debug("OpenAlex 标题检索失败（title=%s）：%s", title, exc)
        return None

    for row in rows:
        cand_title = " ".join(str(row.get("display_name") or row.get("title") or "").split())
        if not cand_title or _title_similarity(title, cand_title) < _TITLE_MATCH_THRESHOLD:
            continue
        aid: str | None = None
        ids = row.get("ids") if isinstance(row.get("ids"), dict) else {}
        for loc in row.get("locations") or []:
            if not isinstance(loc, dict):
                continue
            aid = clean_arxiv_id(loc.get("landing_page_url")) or clean_arxiv_id(loc.get("pdf_url"))
            if aid:
                break
        if not aid:
            aid = clean_arxiv_id(ids.get("doi")) or clean_arxiv_id(row.get("doi"))
        if not aid:
            # Extract arXiv ID from arXiv DOI pattern 10.48550/arXiv.XXXX.XXXXX
            doi_str = str(row.get("doi") or ids.get("doi") or "")
            m = re.search(r"arXiv\.(\d{4}\.\d{4,5})", doi_str, re.IGNORECASE)
            if m:
                aid = m.group(1)

        authors = []
        for auth in (row.get("authorships") or [])[:8]:
            name = str((auth.get("author") or {}).get("display_name") or "").strip()
            if name:
                authors.append(name)
        year = row.get("publication_year")
        return SearchCandidate(
            title=cand_title,
            authors=authors,
            year=int(year) if isinstance(year, int) else None,
            arxiv_id=aid or "",
            url=f"https://arxiv.org/abs/{aid}" if aid else str(row.get("id") or ""),
            source="openalex",
        )
    return None


def _format_authors_short(authors: list[str]) -> str:
    cleaned = [a.strip() for a in authors if a and a.strip()]
    if not cleaned:
        return ""
    if len(cleaned) <= 3:
        return ", ".join(cleaned)
    return f"{cleaned[0]} et al."


def backfill_prior_works_from_arxiv(
    doc: PriorWorksDoc,
    settings: Settings,
    *,
    references: list[ReferenceEntry] | None = None,
    verify_existing_ids: bool = False,
    enable_online_search: bool = True,
    preverified_arxiv: dict[str, SearchCandidate] | None = None,
    stats: RepairStats | None = None,
) -> PriorWorksDoc:
    """3 级权威核验与回填：本地 references.json 对齐 -> 批量 arXiv ID 真伪校验 -> 标题反查补全。"""
    end_year = datetime.now().year + 1
    refs = extract_reference_entries(references)

    # Tier 0: Align against paper's own references.json and sanitize placeholder arxiv_id strings
    stage0: list[PriorWorkEntry] = []
    for entry in doc.prior_works:
        if stats is not None:
            stats.entries_scanned += 1
        raw_aid = (entry.arxiv_id or "").strip()
        cleaned_aid = clean_arxiv_id(raw_aid)
        if raw_aid and not cleaned_aid and stats is not None:
            stats.dirty_ids_cleaned += 1

        matched_ref = match_reference_entry(
            title=entry.title,
            raw_arxiv_id=raw_aid,
            references=refs,
        )
        title = entry.title
        authors = entry.authors
        year = entry.year
        aid = cleaned_aid or ""

        if matched_ref is not None:
            ref_changed = False
            ref_title = " ".join((matched_ref.title or "").split())
            if ref_title and ref_title != title:
                title = ref_title
                ref_changed = True
            ref_authors = _format_ref_authors(matched_ref.authors)
            if ref_authors and not authors:
                authors = ref_authors
                ref_changed = True
            if matched_ref.year is not None and year is None:
                year = matched_ref.year
                ref_changed = True
            ref_aid = clean_arxiv_id(matched_ref.arxiv_id) or clean_arxiv_id(matched_ref.url)
            if ref_aid and not aid:
                aid = ref_aid
                ref_changed = True
            if ref_changed and stats is not None:
                stats.ref_aligned += 1

        stage0.append(
            entry.model_copy(
                update={
                    "title": title,
                    "authors": authors,
                    "year": year,
                    "arxiv_id": aid,
                }
            )
        )

    # Tier 1: Batch-verify all syntactically valid arXiv IDs to catch hallucinated IDs & canonicalize titles
    verified_map: dict[str, SearchCandidate] = dict(preverified_arxiv or {})
    if verify_existing_ids:
        missing_check = [e.arxiv_id for e in stage0 if e.arxiv_id and e.arxiv_id not in verified_map]
        if missing_check:
            verified_map.update(batch_fetch_arxiv_by_ids(missing_check))

    final_entries: list[PriorWorkEntry] = []
    for entry in stage0:
        updated = entry
        if verify_existing_ids and updated.arxiv_id:
            official = verified_map.get(updated.arxiv_id)
            if official is not None:
                if _titles_match_for_id_verification(updated.title, official.title, official.abstract):
                    if stats is not None:
                        stats.ids_verified += 1
                    if official.title != updated.title and stats is not None:
                        stats.titles_canonicalized += 1
                        if len(stats.samples) < 12:
                            stats.samples.append(f"标题规范化: '{updated.title[:40]}' -> '{official.title[:45]}' ({official.arxiv_id})")
                    updated = updated.model_copy(
                        update={
                            "title": official.title,
                            "authors": _format_authors_short(official.authors) or updated.authors,
                            "year": official.year if official.year is not None else updated.year,
                            "arxiv_id": official.arxiv_id,
                        }
                    )
                else:
                    # Hallucinated arXiv ID caught! Clear it so Tier 2 can search by title.
                    logger.warning(
                        "捕获疑似幻觉 arXiv ID：%s 声称标题='%s'，官方实际为 '%s'",
                        updated.arxiv_id,
                        updated.title,
                        official.title,
                    )
                    if stats is not None:
                        stats.hallucinated_ids_caught += 1
                        if len(stats.samples) < 12:
                            stats.samples.append(
                                f"抓获假ID: {updated.arxiv_id} 声称'{updated.title[:35]}' 实际为'{official.title[:35]}'"
                            )
                    updated = updated.model_copy(update={"arxiv_id": ""})

        # Tier 2: Backfill missing arXiv ID via title search
        if not updated.arxiv_id and enable_online_search:
            updated = _backfill_entry(updated, settings, end_year, stats=stats)

        final_entries.append(updated)

    return doc.model_copy(update={"prior_works": final_entries})


def _backfill_entry(
    entry: PriorWorkEntry,
    settings: Settings,
    end_year: int,
    *,
    stats: RepairStats | None = None,
    use_openalex_fallback: bool = False,
) -> PriorWorkEntry:
    if entry.arxiv_id:
        return entry

    match: SearchCandidate | None = None
    try:
        candidates = discovery_search.search(
            entry.title,
            _ARXIV_FOUNDING_YEAR,
            end_year,
            max_results=3,
            settings=settings,
        )
        match = next(
            (
                candidate
                for candidate in candidates
                if _title_similarity(entry.title, candidate.title) >= _TITLE_MATCH_THRESHOLD
            ),
            None,
        )
    except Exception as exc:  # noqa: BLE001 - 回填是尽力而为，不应中断整个 ingest 流程
        logger.warning("先前工作 arXiv 回填检索失败，跳过：title=%s, err=%s", entry.title, exc)

    if match is None and use_openalex_fallback:
        match = _lookup_openalex_by_title(entry.title)

    if match is None:
        return entry

    clean_aid = clean_arxiv_id(match.arxiv_id) or ""
    if clean_aid and stats is not None:
        stats.ids_backfilled += 1
    logger.info("先前工作回填命中：%s -> %s (%s)", entry.title, match.title, clean_aid)
    return entry.model_copy(
        update={
            "title": match.title or entry.title,
            "authors": ", ".join(match.authors) if match.authors else entry.authors,
            "year": match.year if match.year is not None else entry.year,
            "arxiv_id": clean_aid or entry.arxiv_id,
        }
    )


def _load_references_for_slug(paper_dir: Path) -> list[ReferenceEntry]:
    refs_path = paper_dir / "assets" / "references.json"
    if not refs_path.is_file():
        return []
    try:
        raw = json.loads(refs_path.read_text(encoding="utf-8"))
        items = raw if isinstance(raw, list) else (raw.get("references") if isinstance(raw, dict) else [])
        return [ReferenceEntry.model_validate(item) for item in items if isinstance(item, dict)]
    except Exception:
        return []


def repair_library_prior_works(
    artifacts_dir: Path,
    settings: Settings,
    *,
    dry_run: bool = False,
    online_verify_ids: bool = True,
    online_title_backfill: bool = True,
) -> RepairStats:
    """批量清洗并核验存量论文库中的所有 prior_works.json（默认通过批量 arXiv + OpenAlex 自动纠偏）。"""
    stats = RepairStats()
    if not artifacts_dir.is_dir():
        return stats

    paper_dirs = sorted(
        (d for d in artifacts_dir.iterdir() if d.is_dir() and not d.name.startswith(".") and (d / "prior_works.json").is_file()),
        key=lambda p: p.name,
    )

    # Pre-collect all valid arxiv_ids across the entire library so we verify them in minimal batched HTTP calls!
    loaded: list[tuple[Path, PriorWorksDoc, list[ReferenceEntry]]] = []
    all_candidate_ids: set[str] = set()
    for paper_dir in paper_dirs:
        try:
            doc = PriorWorksDoc.model_validate_json((paper_dir / "prior_works.json").read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("跳过无法解析的 prior_works.json (%s): %s", paper_dir.name, exc)
            continue
        refs = _load_references_for_slug(paper_dir)
        loaded.append((paper_dir, doc, refs))
        for entry in doc.prior_works:
            cid = clean_arxiv_id(entry.arxiv_id)
            if cid:
                all_candidate_ids.add(cid)
            else:
                matched = match_reference_entry(title=entry.title, raw_arxiv_id=entry.arxiv_id, references=refs)
                if matched:
                    ref_cid = clean_arxiv_id(matched.arxiv_id) or clean_arxiv_id(matched.url)
                    if ref_cid:
                        all_candidate_ids.add(ref_cid)

    preverified: dict[str, SearchCandidate] = {}
    if online_verify_ids and all_candidate_ids:
        preverified = batch_fetch_arxiv_by_ids(sorted(all_candidate_ids))

    # Build a cross-paper lookup of already-verified titles so missing IDs are repaired locally first!
    verified_by_title: dict[str, SearchCandidate] = {}
    for cand in preverified.values():
        nt = _normalize(cand.title)
        if nt:
            verified_by_title.setdefault(nt, cand)

    # Pass 1: Run Tier 0 + Tier 1 across all papers, collecting remaining unresolved titles
    stage1_docs: list[tuple[Path, PriorWorksDoc, PriorWorksDoc]] = []
    unresolved_titles: dict[str, str] = {}
    for paper_dir, doc, refs in loaded:
        stats.papers_scanned += 1
        repaired = backfill_prior_works_from_arxiv(
            doc,
            settings,
            references=refs,
            verify_existing_ids=online_verify_ids,
            enable_online_search=False,
            preverified_arxiv=preverified,
            stats=stats,
        )
        # Cross-paper free backfill from already-verified arXiv entries
        local_patched: list[PriorWorkEntry] = []
        for entry in repaired.prior_works:
            if not entry.arxiv_id:
                nt = _normalize(entry.title)
                hit = verified_by_title.get(nt) if nt else None
                if hit is not None:
                    stats.ids_backfilled += 1
                    local_patched.append(
                        entry.model_copy(
                            update={
                                "title": hit.title,
                                "authors": _format_authors_short(hit.authors) or entry.authors,
                                "year": hit.year if hit.year is not None else entry.year,
                                "arxiv_id": hit.arxiv_id,
                            }
                        )
                    )
                    continue
                if online_title_backfill and nt and len(nt) >= 6:
                    unresolved_titles.setdefault(nt, entry.title)
            local_patched.append(entry)
        repaired = repaired.model_copy(update={"prior_works": local_patched})
        stage1_docs.append((paper_dir, doc, repaired))

    # Pass 2: Polite arXiv title search for remaining unresolved titles (deduplicated across library)
    title_cache: dict[str, SearchCandidate | None] = {}
    if online_title_backfill and unresolved_titles:
        end_year = datetime.now().year + 1

        def _search_one(title_str: str) -> SearchCandidate | None:
            try:
                cands = discovery_search.search(
                    title_str,
                    _ARXIV_FOUNDING_YEAR,
                    end_year,
                    max_results=3,
                    settings=settings,
                )
                for cand in cands:
                    if _title_similarity(title_str, cand.title) >= _TITLE_MATCH_THRESHOLD:
                        return cand
            except Exception:
                return None
            return None

        for norm_key, title_str in list(unresolved_titles.items())[:80]:
            title_cache[norm_key] = _search_one(title_str)

    for paper_dir, orig_doc, repaired in stage1_docs:
        if online_title_backfill and title_cache:
            patched_entries: list[PriorWorkEntry] = []
            for entry in repaired.prior_works:
                if entry.arxiv_id:
                    patched_entries.append(entry)
                    continue
                norm_key = _normalize(entry.title)
                oa_match = title_cache.get(norm_key) if norm_key else None
                if oa_match is not None:
                    aid = clean_arxiv_id(oa_match.arxiv_id) or ""
                    changed_title = bool(oa_match.title and oa_match.title != entry.title)
                    if aid:
                        stats.ids_backfilled += 1
                    if changed_title:
                        stats.titles_canonicalized += 1
                    patched_entries.append(
                        entry.model_copy(
                            update={
                                "title": oa_match.title or entry.title,
                                "authors": _format_authors_short(oa_match.authors) or entry.authors,
                                "year": oa_match.year if oa_match.year is not None else entry.year,
                                "arxiv_id": aid or entry.arxiv_id,
                            }
                        )
                    )
                else:
                    patched_entries.append(entry)
            repaired = repaired.model_copy(update={"prior_works": patched_entries})

        if repaired.model_dump() != orig_doc.model_dump():
            stats.papers_modified += 1
            if not dry_run:
                (paper_dir / "prior_works.json").write_text(
                    repaired.model_dump_json(indent=2) + "\n",
                    encoding="utf-8",
                )

    return stats
