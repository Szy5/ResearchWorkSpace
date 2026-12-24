from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
import re
import ssl
import time
from typing import Iterable
import xml.etree.ElementTree as ET

import requests

from paper_wiki.core.config import Settings, get_settings
from paper_wiki.discovery.models import SearchCandidate
from paper_wiki.discovery.rate_limit import ArxivThrottle
from paper_wiki.discovery.sources.arxiv_source import (
    ARXIV_API_URL,
    ARXIV_NS,
    ARXIV_RETRYABLE_STATUS_CODES,
    ATOM_NS,
    infer_arxiv_id_from_slug,
    normalize_arxiv_id,
)
from paper_wiki.discovery.sources.hf_daily_source import fetch_hf_daily_papers
from paper_wiki.radar.exceptions import RadarHarvestError
from paper_wiki.radar.models import AcademicGroupRule, IndustryLabRule, RadarPaper, RadarWatchlist

logger = logging.getLogger(__name__)

VERSION_RE = re.compile(r"v(\d+)$", re.IGNORECASE)
GITHUB_URL_RE = re.compile(r"https?://(?:www\.)?(?:github\.com|gitlab\.com)/[^\s,;)\]>\"']+", re.IGNORECASE)
HF_URL_RE = re.compile(r"https?://(?:www\.)?huggingface\.co/[^\s,;)\]>\"']+", re.IGNORECASE)
VENUE_RE = re.compile(
    r"\b(ICLR|NeurIPS|NIPS|ICML|ACL|EMNLP|NAACL|CVPR|ICCV|ECCV|AAAI|IJCAI|KDD|WWW|SIGIR|COLM|TACL|COLING)"
    r"(?:\s*['’]?\s*(20\d{2}))?\b",
    re.IGNORECASE,
)
OPENALEX_WORKS_URL = "https://api.openalex.org/works"
RADAR_ARXIV_HEADERS = {
    "User-Agent": "PaperLens-WeeklyRadar/1.0 (+https://arxiv.org)",
    "Connection": "close",
}
RADAR_ARXIV_MIN_PAGE_SIZE = 50


def _clean_text(value: str) -> str:
    return " ".join((value or "").split())


def _parse_datetime(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _extract_urls(pattern: re.Pattern[str], *texts: str) -> list[str]:
    seen: set[str] = set()
    urls: list[str] = []
    for text in texts:
        for match in pattern.findall(text or ""):
            cleaned = match.rstrip(".,;:)]}>\"'")
            key = cleaned.lower()
            if cleaned and key not in seen:
                seen.add(key)
                urls.append(cleaned)
    return urls


def _extract_accepted_venue(comment: str) -> str | None:
    if not comment:
        return None
    lower = comment.lower()
    if any(token in lower for token in ("rejected", "withdrawn", "submitted to", "under review")):
        # Only count accepted/published mentions unless explicitly accepted
        if "accepted" not in lower and "published" not in lower and "appear" not in lower:
            return None
    match = VENUE_RE.search(comment)
    if not match:
        return None
    venue = match.group(1).upper()
    if venue == "NIPS":
        venue = "NeurIPS"
    year = match.group(2)
    return f"{venue} {year}" if year else venue


def parse_arxiv_atom_entries(payload: str, *, week_id: str = "") -> list[RadarPaper]:
    """Parse arXiv Atom XML into rich RadarPaper records (categories, version, comment, links)."""
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise RadarHarvestError(f"arXiv Atom XML parse failed: {exc}") from exc

    papers: list[RadarPaper] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        raw_id = (entry.findtext("atom:id", default="", namespaces=ATOM_NS) or "").rsplit("/", 1)[-1].strip()
        if not raw_id:
            continue
        ver_match = VERSION_RE.search(raw_id)
        version = int(ver_match.group(1)) if ver_match else 1
        arxiv_id = normalize_arxiv_id(raw_id)
        if not arxiv_id:
            continue

        title = _clean_text(entry.findtext("atom:title", default="", namespaces=ATOM_NS))
        if not title:
            continue
        abstract = _clean_text(entry.findtext("atom:summary", default="", namespaces=ATOM_NS))
        comment = _clean_text(entry.findtext("arxiv:comment", default="", namespaces=ARXIV_NS))

        authors = [
            _clean_text(author.findtext("atom:name", default="", namespaces=ATOM_NS))
            for author in entry.findall("atom:author", ATOM_NS)
            if _clean_text(author.findtext("atom:name", default="", namespaces=ATOM_NS))
        ]

        primary_el = entry.find("arxiv:primary_category", ARXIV_NS)
        primary_category = primary_el.attrib.get("term", "").strip() if primary_el is not None else ""
        categories: list[str] = []
        for cat_el in entry.findall("atom:category", ATOM_NS):
            term = cat_el.attrib.get("term", "").strip()
            if term and term not in categories:
                categories.append(term)
        if not primary_category and categories:
            primary_category = categories[0]
        if primary_category and primary_category not in categories:
            categories.insert(0, primary_category)

        submitted_at = _parse_datetime(entry.findtext("atom:published", default="", namespaces=ATOM_NS))
        updated_at = _parse_datetime(entry.findtext("atom:updated", default="", namespaces=ATOM_NS))

        code_urls = _extract_urls(GITHUB_URL_RE, comment, abstract)
        model_urls = _extract_urls(HF_URL_RE, comment, abstract)
        accepted_venue = _extract_accepted_venue(comment)

        papers.append(
            RadarPaper(
                arxiv_id=arxiv_id,
                version=version,
                title=title,
                abstract=abstract,
                authors=authors,
                primary_category=primary_category,
                categories=categories,
                submitted_at=submitted_at,
                updated_at=updated_at,
                url=f"https://arxiv.org/abs/{arxiv_id}",
                comment=comment,
                code_urls=code_urls,
                model_urls=model_urls,
                accepted_venue=accepted_venue,
                week_id=week_id,
            )
        )
    return papers


def parse_categories(raw_categories: str | Iterable[str]) -> list[str]:
    if isinstance(raw_categories, str):
        parts = re.split(r"[+,\s]+", raw_categories.strip())
    else:
        parts = [str(part).strip() for part in raw_categories]
    cleaned: list[str] = []
    for part in parts:
        if part and part not in cleaned:
            cleaned.append(part)
    return cleaned


def harvest_arxiv_week(
    categories: list[str],
    start_date: date,
    end_date: date,
    *,
    week_id: str,
    settings: Settings | None = None,
    page_size: int = 200,
    max_papers: int = 4000,
) -> list[RadarPaper]:
    """Paginate export.arxiv.org API to collect all papers submitted in [start_date, end_date]."""
    settings = settings or get_settings()
    if not categories:
        raise RadarHarvestError("At least one arXiv category is required for weekly harvest.")

    cat_expr = " OR ".join(f"cat:{cat}" for cat in categories)
    date_expr = f"submittedDate:[{start_date.strftime('%Y%m%d')}0000 TO {end_date.strftime('%Y%m%d')}2359]"
    search_query = f"({cat_expr}) AND {date_expr}"

    throttle = ArxivThrottle(settings.arxiv_min_interval)
    deduped: dict[str, RadarPaper] = {}
    start = 0
    current_page_size = max(1, page_size)

    while start < max_papers:
        batch_size = min(current_page_size, max_papers - start)
        try:
            payload = _fetch_arxiv_page(
                search_query=search_query,
                start=start,
                max_results=batch_size,
                throttle=throttle,
                timeout=settings.fetch_download_timeout_seconds,
            )
        except RadarHarvestError as exc:
            if isinstance(exc.__cause__, requests.Timeout) and batch_size > RADAR_ARXIV_MIN_PAGE_SIZE:
                next_page_size = max(RADAR_ARXIV_MIN_PAGE_SIZE, batch_size // 2)
                logger.warning(
                    "arXiv 周度分页在 start=%d, max_results=%d 超时，自动缩小分页至 %d 重试：%s",
                    start,
                    batch_size,
                    next_page_size,
                    exc.__cause__,
                )
                current_page_size = next_page_size
                continue
            raise
        entries = parse_arxiv_atom_entries(payload, week_id=week_id)
        if not entries:
            break

        for paper in entries:
            existing = deduped.get(paper.arxiv_id)
            if existing is None:
                deduped[paper.arxiv_id] = paper
            else:
                merged_cats = list(dict.fromkeys([*existing.categories, *paper.categories]))
                deduped[paper.arxiv_id] = existing.model_copy(update={"categories": merged_cats})

        logger.info(
            "arXiv 周度分页拉取：week=%s, start=%d, got=%d, total_unique=%d",
            week_id,
            start,
            len(entries),
            len(deduped),
        )
        if len(entries) < batch_size:
            break
        start += batch_size

    papers = list(deduped.values())
    papers.sort(
        key=lambda p: (
            p.submitted_at.isoformat() if p.submitted_at else "",
            p.arxiv_id,
        ),
        reverse=True,
    )
    return papers


def _fetch_arxiv_page(
    *,
    search_query: str,
    start: int,
    max_results: int,
    throttle: ArxivThrottle,
    timeout: float,
    max_attempts: int = 3,
) -> str:
    read_timeout = max(1.0, float(timeout))
    connect_timeout = min(15.0, read_timeout)
    request_timeout = (connect_timeout, read_timeout)
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        throttle.acquire()
        try:
            response = requests.get(
                ARXIV_API_URL,
                params={
                    "search_query": search_query,
                    "start": start,
                    "max_results": max_results,
                    "sortBy": "submittedDate",
                    "sortOrder": "descending",
                },
                headers=RADAR_ARXIV_HEADERS,
                timeout=request_timeout,
            )
            status_code = getattr(response, "status_code", 200)
            if status_code in ARXIV_RETRYABLE_STATUS_CODES:
                raise requests.HTTPError(f"HTTP {status_code}", response=response)
            response.raise_for_status()
            return response.text
        except (requests.RequestException, ssl.SSLError) as exc:
            last_exc = exc
            retryable = True
            if isinstance(exc, requests.HTTPError):
                err_status = getattr(exc.response, "status_code", None)
                retryable = err_status in ARXIV_RETRYABLE_STATUS_CODES
            if attempt >= max_attempts or not retryable:
                break
            backoff = min(15.0, 3.0 * attempt)
            logger.warning("arXiv 分页请求重试 (%d/%d), %.1fs 后重试：%s", attempt, max_attempts, backoff, exc)
            time.sleep(backoff)
    raise RadarHarvestError(f"arXiv weekly harvest failed at start={start}: {last_exc}") from last_exc


def harvest_hf_week(
    start_date: date,
    end_date: date,
    *,
    settings: Settings | None = None,
) -> tuple[dict[str, SearchCandidate], list[str]]:
    """Aggregate Hugging Face Daily Papers across all dates in [start_date, end_date]."""
    settings = settings or get_settings()
    aggregated: dict[str, SearchCandidate] = {}
    warnings: list[str] = []

    current = start_date
    while current <= end_date:
        day_str = current.isoformat()
        try:
            items = fetch_hf_daily_papers(target_date=day_str, limit=100, settings=settings)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"HF Daily ({day_str}) 拉取失败，已跳过：{exc}")
            logger.warning("HF Daily 拉取失败 date=%s: %s", day_str, exc)
            current += timedelta(days=1)
            continue

        for item in items:
            key = normalize_arxiv_id(item.arxiv_id)
            if not key:
                continue
            existing = aggregated.get(key)
            if existing is None:
                aggregated[key] = item.model_copy(update={"arxiv_id": key})
            else:
                aggregated[key] = existing.model_copy(
                    update={
                        "upvotes": max(existing.upvotes or 0, item.upvotes or 0),
                        "num_comments": max(existing.num_comments or 0, item.num_comments or 0),
                        "organization": existing.organization or item.organization,
                        "github_repo": existing.github_repo or item.github_repo,
                        "github_stars": max(existing.github_stars or 0, item.github_stars or 0)
                        if (existing.github_stars is not None or item.github_stars is not None)
                        else None,
                        "project_page": existing.project_page or item.project_page,
                    }
                )
        current += timedelta(days=1)

    return aggregated, warnings


def merge_hf_signals(
    papers: list[RadarPaper],
    hf_map: dict[str, SearchCandidate],
    *,
    week_id: str,
) -> tuple[list[RadarPaper], int]:
    """Merge HF Weekly Daily Papers signals into harvested arXiv papers (and append HF-only hits)."""
    by_id: dict[str, RadarPaper] = {p.arxiv_id: p for p in papers}
    matched = 0

    for arxiv_id, cand in hf_map.items():
        existing = by_id.get(arxiv_id)
        if existing is not None:
            matched += 1
            code_urls = list(existing.code_urls)
            if cand.github_repo and cand.github_repo not in code_urls:
                code_urls.append(cand.github_repo)
            institutions = list(existing.institutions)
            if cand.organization and cand.organization not in institutions:
                institutions.append(cand.organization)
            by_id[arxiv_id] = existing.model_copy(
                update={
                    "hf_upvotes": max(existing.hf_upvotes, cand.upvotes or 0),
                    "hf_comments": max(existing.hf_comments, cand.num_comments or 0),
                    "hf_organization": existing.hf_organization or cand.organization,
                    "github_stars": cand.github_stars if cand.github_stars is not None else existing.github_stars,
                    "project_page": existing.project_page or cand.project_page,
                    "code_urls": code_urls,
                    "institutions": institutions,
                }
            )
        else:
            # Keep high-signal HF papers even if their primary category fell outside the arXiv filter
            matched += 1
            code_urls = [cand.github_repo] if cand.github_repo else []
            institutions = [cand.organization] if cand.organization else []
            by_id[arxiv_id] = RadarPaper(
                arxiv_id=arxiv_id,
                version=1,
                title=cand.title,
                abstract=cand.abstract,
                authors=list(cand.authors),
                primary_category="HF-External",
                categories=["HF-External"],
                url=cand.url or f"https://arxiv.org/abs/{arxiv_id}",
                code_urls=code_urls,
                project_page=cand.project_page,
                hf_upvotes=cand.upvotes or 0,
                hf_comments=cand.num_comments or 0,
                hf_organization=cand.organization,
                github_stars=cand.github_stars,
                institutions=institutions,
                week_id=week_id,
            )

    return list(by_id.values()), matched


def enrich_with_openalex(
    papers: list[RadarPaper],
    *,
    settings: Settings | None = None,
    batch_size: int = 50,
) -> tuple[list[RadarPaper], int, list[str]]:
    """Batch-query OpenAlex by arXiv ID to enrich author institutions (graceful fallback)."""
    settings = settings or get_settings()
    if not settings.radar_openalex_enabled or not papers:
        return papers, 0, []

    warnings: list[str] = []
    inst_by_id: dict[str, list[str]] = {}
    headers = {"Accept": "application/json", "User-Agent": "PaperLens-WeeklyRadar/1.0"}
    if settings.radar_openalex_mailto:
        headers["User-Agent"] = f"PaperLens-WeeklyRadar/1.0 (mailto:{settings.radar_openalex_mailto})"

    ids = [p.arxiv_id for p in papers if p.arxiv_id]
    for offset in range(0, len(ids), batch_size):
        chunk = ids[offset : offset + batch_size]
        filter_expr = "ids.arxiv:" + "|".join(chunk)
        params: dict[str, object] = {
            "filter": filter_expr,
            "per-page": len(chunk),
            "select": "ids,authorships",
        }
        if settings.radar_openalex_mailto:
            params["mailto"] = settings.radar_openalex_mailto
        try:
            resp = requests.get(OPENALEX_WORKS_URL, params=params, headers=headers, timeout=15.0)
            resp.raise_for_status()
            results = resp.json().get("results") or []
        except requests.RequestException as exc:
            warnings.append(f"OpenAlex 批量补全失败（batch {offset // batch_size + 1}），已降级跳过：{exc}")
            logger.warning("OpenAlex 批量补全失败：%s", exc)
            continue

        for work in results:
            if not isinstance(work, dict):
                continue
            work_ids = work.get("ids") or {}
            raw_arxiv = str(work_ids.get("arxiv") or "")
            norm_id = normalize_arxiv_id(raw_arxiv.rsplit("/", 1)[-1]) if raw_arxiv else ""
            if not norm_id:
                continue
            names: list[str] = []
            for authorship in work.get("authorships") or []:
                if not isinstance(authorship, dict):
                    continue
                for inst in authorship.get("institutions") or []:
                    if isinstance(inst, dict):
                        display = str(inst.get("display_name") or "").strip()
                        if display and display not in names:
                            names.append(display)
                for raw_aff in authorship.get("raw_affiliation_strings") or []:
                    cleaned = _clean_text(str(raw_aff))
                    if cleaned and cleaned not in names and len(cleaned) <= 120:
                        names.append(cleaned)
            if names:
                inst_by_id[norm_id] = names

    enriched_count = 0
    updated: list[RadarPaper] = []
    for paper in papers:
        extra = inst_by_id.get(paper.arxiv_id)
        if not extra:
            updated.append(paper)
            continue
        merged = list(dict.fromkeys([*paper.institutions, *extra]))
        enriched_count += 1
        updated.append(paper.model_copy(update={"institutions": merged}))
    return updated, enriched_count, warnings


def _normalize_person_name(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", (name or "").lower())
    return " ".join(cleaned.split())


def _match_industry_rule(paper: RadarPaper, rule: IndustryLabRule) -> bool:
    org_candidates = [
        paper.hf_organization,
        *paper.institutions,
        *(paper.html_verification.verified_affiliations if paper.html_verification else []),
    ]
    normalized_orgs = [o.lower() for o in org_candidates if o]
    hf_org_lower = paper.hf_organization.strip().lower()

    if hf_org_lower:
        for hf_key in rule.hf_orgs:
            if hf_key.lower() == hf_org_lower or hf_key.lower() in hf_org_lower:
                return True

    for org in normalized_orgs:
        for alias in rule.aliases:
            token = alias.strip().lower()
            if not token:
                continue
            if re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", org):
                return True
        for domain in rule.email_domains:
            if domain.lower() in org:
                return True

    # Also check comment / project page for explicit lab domains or official org handles
    extra_text = " ".join([paper.comment, paper.project_page, *paper.code_urls, *paper.model_urls]).lower()
    for domain in rule.email_domains:
        if f"@{domain.lower()}" in extra_text:
            return True
    for hf_key in rule.hf_orgs:
        token = hf_key.strip().lower()
        if len(token) >= 4 and (
            f"github.com/{token}/" in extra_text or f"huggingface.co/{token}/" in extra_text
        ):
            return True
    return False


def _match_academic_rule(paper: RadarPaper, rule: AcademicGroupRule) -> tuple[list[str], bool]:
    """Return (matched_pi_names, disambiguation_pending) for an academic group rule."""
    if not paper.authors:
        return [], False

    # Category guard: skip papers totally outside the group's research categories
    if rule.allowed_categories and paper.categories and "HF-External" not in paper.categories:
        if not any(cat in rule.allowed_categories for cat in paper.categories):
            return [], False

    tail_size = max(1, rule.last_n_authors)
    senior_authors = paper.authors if len(paper.authors) <= tail_size else paper.authors[-tail_size:]
    norm_senior = {_normalize_person_name(author) for author in senior_authors}

    matched_pis: list[str] = []
    for pi in rule.pis:
        variants = [pi, *rule.pi_aliases.get(pi, [])]
        if any(_normalize_person_name(variant) in norm_senior for variant in variants):
            matched_pis.append(pi)

    if not matched_pis:
        return [], False

    if not rule.disambiguate:
        return matched_pis, False

    # High-collision PI disambiguation using available affiliation evidence
    aff_pool = [
        paper.hf_organization,
        *paper.institutions,
        *(paper.html_verification.verified_affiliations if paper.html_verification else []),
        paper.comment,
    ]
    aff_text = " ".join(part for part in aff_pool if part).lower()
    has_aff_evidence = bool(
        paper.institutions
        or paper.hf_organization
        or (paper.html_verification and paper.html_verification.verified_affiliations)
    )
    if has_aff_evidence:
        if any(kw.lower() in aff_text for kw in rule.affiliation_keywords):
            return matched_pis, False
        # Affiliation exists and belongs to a different institution -> reject collision
        return [], False

    # No affiliation evidence yet: mark pending so HTML header check can verify
    return matched_pis, True


def match_watchlist(
    papers: list[RadarPaper],
    watchlist: RadarWatchlist,
    *,
    strict_disambiguate: bool = False,
) -> list[RadarPaper]:
    """Match all papers against industry lab rules and academic PI group rules."""
    updated: list[RadarPaper] = []
    for paper in papers:
        matched_labs = [rule.name for rule in watchlist.industry_labs if _match_industry_rule(paper, rule)]
        matched_groups: list[str] = []
        matched_pis: list[str] = []
        pending_any = False

        for group in watchlist.academic_groups:
            pis, pending = _match_academic_rule(paper, group)
            if not pis:
                continue
            if pending and strict_disambiguate:
                continue
            matched_groups.append(group.name)
            for pi in pis:
                if pi not in matched_pis:
                    matched_pis.append(pi)
            if pending:
                pending_any = True

        updated.append(
            paper.model_copy(
                update={
                    "matched_industry_labs": matched_labs,
                    "matched_academic_groups": matched_groups,
                    "matched_pis": matched_pis,
                    "disambiguation_pending": pending_any,
                }
            )
        )
    return updated


def mark_existing_library_papers(papers: list[RadarPaper], settings: Settings) -> list[RadarPaper]:
    """Tag papers that are already ingested in Paper-Wiki's local artifacts library."""
    artifacts_dir = settings.resolved_artifacts_dir()
    if not artifacts_dir.is_dir():
        return papers

    known: set[str] = set()
    for manifest_path in artifacts_dir.glob("*/manifest.json"):
        inferred = infer_arxiv_id_from_slug(manifest_path.parent.name)
        if inferred:
            known.add(normalize_arxiv_id(inferred).lower())
    if not known:
        return papers

    return [
        p.model_copy(update={"in_library": normalize_arxiv_id(p.arxiv_id).lower() in known})
        for p in papers
    ]
