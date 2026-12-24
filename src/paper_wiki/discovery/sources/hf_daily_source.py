from __future__ import annotations

from datetime import date, datetime
import logging
from typing import Any

import requests

from paper_wiki.core.config import Settings, get_settings
from paper_wiki.discovery.models import SearchCandidate

logger = logging.getLogger(__name__)

HF_DAILY_PAPERS_URL = "https://huggingface.co/api/daily_papers"
HF_MIRROR_DAILY_PAPERS_URL = "https://hf-mirror.com/api/daily_papers"
HF_DAILY_PAPERS_URLS = (HF_DAILY_PAPERS_URL, HF_MIRROR_DAILY_PAPERS_URL)


def _parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def fetch_hf_daily_papers(
    *,
    target_date: str | None = None,
    limit: int = 50,
    settings: Settings | None = None,
) -> list[SearchCandidate]:
    """Fetch curated daily AI/CS papers from Hugging Face Daily Papers (no API key required)."""
    settings = settings or get_settings()
    params: dict[str, Any] = {}
    if target_date:
        params["date"] = target_date
    read_timeout = min(15.0, float(settings.fetch_download_timeout_seconds))
    timeout = (5.0, read_timeout)
    headers = {"Accept": "application/json", "User-Agent": "PaperLens/1.0"}

    response: requests.Response | None = None
    last_exc: Exception | None = None
    for idx, endpoint in enumerate(HF_DAILY_PAPERS_URLS):
        try:
            candidate_resp = requests.get(
                endpoint,
                params=params,
                timeout=timeout,
                headers=headers,
            )
            candidate_resp.raise_for_status()
            response = candidate_resp
            if idx > 0:
                logger.info("HF Daily Papers fetched via fallback mirror %s", endpoint)
            break
        except requests.RequestException as exc:
            last_exc = exc
            logger.warning("HF Daily Papers endpoint %s failed (%s)", endpoint, exc)
    if response is None:
        assert last_exc is not None
        raise last_exc
    rows = response.json()
    if not isinstance(rows, list):
        return []

    candidates: list[SearchCandidate] = []
    seen_ids: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        paper = row.get("paper") if isinstance(row.get("paper"), dict) else {}
        arxiv_id = str(paper.get("id") or "").strip()
        if not arxiv_id or arxiv_id in seen_ids:
            continue
        seen_ids.add(arxiv_id)

        title = " ".join(str(row.get("title") or paper.get("title") or "").split())
        if not title:
            continue
        abstract = " ".join(str(paper.get("summary") or row.get("summary") or "").split())

        raw_authors = paper.get("authors") or []
        authors: list[str] = []
        for author in raw_authors:
            if isinstance(author, dict):
                name = str(author.get("name") or "").strip()
                if name:
                    authors.append(name)
            elif isinstance(author, str) and author.strip():
                authors.append(author.strip())

        pub_date = _parse_date(str(paper.get("publishedAt") or row.get("publishedAt") or ""))
        upvotes = paper.get("upvotes")
        num_comments = row.get("numComments")
        org_obj = row.get("organization") or paper.get("organization")
        organization = ""
        if isinstance(org_obj, dict):
            organization = str(org_obj.get("fullname") or org_obj.get("name") or "").strip()
        elif isinstance(org_obj, str):
            organization = org_obj.strip()
        github_repo = str(paper.get("githubRepo") or row.get("githubRepo") or "").strip()
        github_stars_raw = paper.get("githubStars") if paper.get("githubStars") is not None else row.get("githubStars")
        github_stars = int(github_stars_raw) if isinstance(github_stars_raw, (int, float)) else None
        project_page = str(paper.get("projectPage") or row.get("projectPage") or "").strip()

        candidates.append(
            SearchCandidate(
                title=title,
                authors=authors,
                year=pub_date.year if pub_date else date.today().year,
                abstract=abstract,
                url=f"https://arxiv.org/abs/{arxiv_id}",
                venue="HF Daily",
                arxiv_id=arxiv_id,
                publication_date=pub_date,
                source="hf_daily",
                upvotes=int(upvotes) if isinstance(upvotes, (int, float)) else 0,
                num_comments=int(num_comments) if isinstance(num_comments, (int, float)) else 0,
                organization=organization,
                github_repo=github_repo,
                github_stars=github_stars,
                project_page=project_page,
            )
        )

    candidates.sort(key=lambda item: (item.upvotes or 0, item.num_comments or 0), reverse=True)
    return candidates[:limit]
