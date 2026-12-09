from __future__ import annotations

import requests

from paper_wiki.discovery.sources import hf_daily_source


class _FakeResponse:
    def __init__(self, payload: object, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self) -> object:
        return self._payload


def test_fetch_hf_daily_papers_falls_back_to_mirror_on_primary_failure(monkeypatch) -> None:
    requested_urls: list[str] = []

    def fake_get(url: str, **kwargs):
        requested_urls.append(url)
        if url == hf_daily_source.HF_DAILY_PAPERS_URL:
            raise requests.ConnectTimeout("timed out")
        return _FakeResponse(
            [
                {
                    "title": "Mirror Paper",
                    "numComments": 7,
                    "paper": {
                        "id": "2612.01234",
                        "summary": "A fast agent paper.",
                        "authors": [{"name": "Alice"}],
                        "publishedAt": "2026-12-05T00:00:00.000Z",
                        "upvotes": 42,
                    },
                }
            ]
        )

    monkeypatch.setattr(hf_daily_source.requests, "get", fake_get)

    papers = hf_daily_source.fetch_hf_daily_papers(limit=10)

    assert requested_urls == [
        hf_daily_source.HF_DAILY_PAPERS_URL,
        hf_daily_source.HF_MIRROR_DAILY_PAPERS_URL,
    ]
    assert len(papers) == 1
    assert papers[0].arxiv_id == "2612.01234"
    assert papers[0].upvotes == 42
    assert papers[0].num_comments == 7
    assert papers[0].source == "hf_daily"
