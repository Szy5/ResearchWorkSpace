from __future__ import annotations

import logging
import re
import ssl

from bs4 import BeautifulSoup
import requests

from paper_wiki.core.config import Settings, get_settings
from paper_wiki.discovery.rate_limit import ArxivThrottle
from paper_wiki.radar.models import PaperHtmlVerification, RadarPaper

logger = logging.getLogger(__name__)

GITHUB_URL_RE = re.compile(r"https?://(?:www\.)?(?:github\.com|gitlab\.com|huggingface\.co)/[^\s,;)\]>\"']+", re.IGNORECASE)
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
IGNORED_CODE_URL_SUBSTRINGS = (
    "github.com/arxiv/html_feedback",
    "github.com/arxiv/",
    "github.com/brucemiller/latexml",
    "huggingface.co/spaces/arxiv",
)


def is_valid_paper_code_url(url: str) -> bool:
    """Filter out boilerplate platform/feedback links embedded in arXiv HTML templates."""
    lower = (url or "").strip().lower()
    if not lower:
        return False
    return not any(bad in lower for bad in IGNORED_CODE_URL_SUBSTRINGS)


def _clean(text: str) -> str:
    return " ".join((text or "").split())


def parse_arxiv_html(arxiv_id: str, html_text: str, *, source_url: str = "") -> PaperHtmlVerification:
    """Extract affiliations, code links, and key intro/experiment/limitation snippets from arXiv HTML."""
    soup = BeautifulSoup(html_text, "html.parser")

    affiliations: list[str] = []
    author_container = soup.find(class_=re.compile(r"ltx_authors"))
    if author_container is not None:
        for node in author_container.find_all(class_=re.compile(r"ltx_contact|ltx_author_notes|ltx_role_affiliation")):
            text = _clean(node.get_text(" "))
            if text and text not in affiliations and len(text) <= 180:
                affiliations.append(text)
        # Also collect raw email addresses in author header for lab domain matching
        header_text = _clean(author_container.get_text(" "))
        for email in EMAIL_RE.findall(header_text):
            if email not in affiliations:
                affiliations.append(email)
        if not affiliations and header_text:
            affiliations.append(header_text[:240])

    # Extract GitHub / HuggingFace links across abstract and introduction
    code_urls: list[str] = []
    seen_urls: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip().rstrip(".,;)")
        if GITHUB_URL_RE.fullmatch(href) and is_valid_paper_code_url(href):
            key = href.lower()
            if key not in seen_urls:
                seen_urls.add(key)
                code_urls.append(href)
                if len(code_urls) >= 5:
                    break

    intro_parts: list[str] = []
    exp_parts: list[str] = []
    limit_parts: list[str] = []

    for section in soup.find_all("section", class_=re.compile(r"ltx_section")):
        heading_el = section.find(re.compile(r"^h[1-4]$"))
        heading = _clean(heading_el.get_text(" ")).lower() if heading_el else ""
        paragraphs = [_clean(p.get_text(" ")) for p in section.find_all("p", recursive=True)]
        body = " ".join(p for p in paragraphs if len(p) >= 30)
        if not body:
            continue

        if not intro_parts and ("introduction" in heading or heading.startswith("1 ")):
            intro_parts.append(body[:750])
        elif not exp_parts and any(
            token in heading for token in ("experiment", "evaluation", "result", "benchmark", "main finding")
        ):
            exp_parts.append(body[:750])
        elif not limit_parts and any(
            token in heading for token in ("limitation", "conclusion", "discussion", "broader impact", "future work")
        ):
            limit_parts.append(body[:650])

    return PaperHtmlVerification(
        arxiv_id=arxiv_id,
        source_url=source_url or f"https://arxiv.org/html/{arxiv_id}",
        verified_affiliations=affiliations[:10],
        intro_highlights=" ".join(intro_parts)[:750],
        experiment_highlights=" ".join(exp_parts)[:750],
        limitations_snippet=" ".join(limit_parts)[:650],
        code_urls=code_urls,
    )


def fetch_arxiv_html_verification(
    arxiv_id: str,
    *,
    throttle: ArxivThrottle | None = None,
    settings: Settings | None = None,
) -> PaperHtmlVerification | None:
    """Fetch https://arxiv.org/html/{arxiv_id} and extract lightweight verification facts."""
    settings = settings or get_settings()
    url = f"https://arxiv.org/html/{arxiv_id}"
    read_timeout = min(20.0, max(1.0, float(settings.fetch_download_timeout_seconds)))
    if throttle is not None:
        throttle.acquire()
    try:
        resp = requests.get(
            url,
            headers={
                "User-Agent": "PaperLens-WeeklyRadar/1.0 (+https://arxiv.org)",
                "Connection": "close",
            },
            timeout=(min(10.0, read_timeout), read_timeout),
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        if "<html" not in resp.text[:2000].lower():
            return None
        return parse_arxiv_html(arxiv_id, resp.text, source_url=url)
    except (requests.RequestException, ssl.SSLError) as exc:
        logger.debug("arXiv HTML 验真不可用（已跳过）：%s (%s)", arxiv_id, exc)
        return None


def verify_papers_via_arxiv_html(
    papers: list[RadarPaper],
    target_ids: list[str],
    *,
    settings: Settings | None = None,
    limit: int | None = None,
) -> tuple[list[RadarPaper], int]:
    """Attach PaperHtmlVerification (and discovered code URLs/affiliations) to selected papers."""
    settings = settings or get_settings()
    cap = settings.radar_html_verify_limit if limit is None else max(0, limit)
    if cap == 0 or not target_ids:
        return papers, 0

    throttle = ArxivThrottle(min(settings.arxiv_min_interval, 3.0))
    by_id = {p.arxiv_id: p for p in papers}
    verified_count = 0

    for arxiv_id in target_ids[:cap]:
        paper = by_id.get(arxiv_id)
        if paper is None or paper.html_verification is not None:
            continue
        verification = fetch_arxiv_html_verification(arxiv_id, throttle=throttle, settings=settings)
        if verification is None:
            continue
        verified_count += 1
        merged_code = list(dict.fromkeys([*paper.code_urls, *(u for u in verification.code_urls if "github.com" in u.lower() or "gitlab.com" in u.lower())]))
        merged_models = list(dict.fromkeys([*paper.model_urls, *(u for u in verification.code_urls if "huggingface.co" in u.lower())]))
        merged_inst = list(dict.fromkeys([*paper.institutions, *verification.verified_affiliations]))
        by_id[arxiv_id] = paper.model_copy(
            update={
                "html_verification": verification,
                "code_urls": merged_code,
                "model_urls": merged_models,
                "institutions": merged_inst,
            }
        )

    return [by_id[p.arxiv_id] for p in papers], verified_count
