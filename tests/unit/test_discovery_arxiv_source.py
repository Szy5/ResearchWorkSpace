from __future__ import annotations

import io
from pathlib import Path
import tarfile

import pytest
import requests

from paper_wiki.core.config import Settings
from paper_wiki.discovery.exceptions import ArxivAPIError
from paper_wiki.discovery.models import SearchCandidate
from paper_wiki.discovery.sources import arxiv_source


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", None)


ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2401.12345v2</id>
    <updated>2024-01-03T00:00:00Z</updated>
    <published>2024-01-02T00:00:00Z</published>
    <title>  Test   Paper  </title>
    <summary> A useful abstract. </summary>
    <author><name>Ada Lovelace</name></author>
    <category term="cs.AI"/>
    <arxiv:announce_type>new</arxiv:announce_type>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2401.99999v1</id>
    <updated>2024-01-04T00:00:00Z</updated>
    <published>2024-01-04T00:00:00Z</published>
    <title>Updated Paper</title>
    <summary>Only an update.</summary>
    <arxiv:announce_type>replace</arxiv:announce_type>
  </entry>
</feed>
"""


class FakeResponse:
    def __init__(
        self,
        text: str = "",
        content: bytes = b"ok",
        status_code: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.text = text
        self.content = content
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def iter_content(self, chunk_size: int) -> list[bytes]:
        return [self.content]


def test_daily_candidates_parses_only_new_entries(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(arxiv_source.ArxivThrottle, "acquire", lambda self: None)
    monkeypatch.setattr(arxiv_source.requests, "get", lambda *args, **kwargs: FakeResponse(text=ATOM))
    settings = Settings(project_root=tmp_path, raw_dir=tmp_path / "raw", artifacts_dir=tmp_path / "artifacts")

    candidates = arxiv_source.daily_candidates("cs.AI", settings=settings)

    assert candidates == [
        SearchCandidate(
            title="Test Paper",
            authors=["Ada Lovelace"],
            year=2024,
            abstract="A useful abstract.",
            url="https://arxiv.org/abs/2401.12345",
            venue="cs.AI",
            arxiv_id="2401.12345",
            publication_date="2024-01-02",
            source="arxiv",
        )
    ]


RSS_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>oai:arXiv.org:2607.10562</id>
    <updated>2026-07-14T00:00:00Z</updated>
    <published>2026-07-14T00:00:00Z</published>
    <title>RSS Feed Paper</title>
    <summary>An abstract from the daily RSS feed.</summary>
    <author><name>Grace Hopper</name></author>
    <category term="cs.AI"/>
    <arxiv:announce_type>new</arxiv:announce_type>
  </entry>
</feed>
"""


def test_daily_candidates_normalizes_oai_style_rss_ids(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(arxiv_source.ArxivThrottle, "acquire", lambda self: None)
    monkeypatch.setattr(arxiv_source.requests, "get", lambda *args, **kwargs: FakeResponse(text=RSS_ATOM))
    settings = Settings(project_root=tmp_path, raw_dir=tmp_path / "raw", artifacts_dir=tmp_path / "artifacts")

    candidates = arxiv_source.daily_candidates("cs.AI", settings=settings)

    assert candidates[0].arxiv_id == "2607.10562"
    assert candidates[0].url == "https://arxiv.org/abs/2607.10562"


def test_daily_candidates_falls_back_to_api_when_rss_is_empty(monkeypatch, tmp_path: Path) -> None:
    empty_feed = '<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom"></feed>'
    calls: list[str] = []

    def fake_get(url: str, *args, **kwargs):
        calls.append(url)
        if "rss.arxiv.org" in url:
            return FakeResponse(text=empty_feed)
        return FakeResponse(text=ATOM)

    monkeypatch.setattr(arxiv_source.ArxivThrottle, "acquire", lambda self: None)
    monkeypatch.setattr(arxiv_source.requests, "get", fake_get)
    settings = Settings(project_root=tmp_path, raw_dir=tmp_path / "raw", artifacts_dir=tmp_path / "artifacts")

    candidates = arxiv_source.daily_candidates("cs.AI", settings=settings)

    assert len(calls) == 2
    assert "export.arxiv.org" in calls[1]
    assert len(candidates) >= 1


def test_normalize_arxiv_id_strips_oai_prefix() -> None:
    assert arxiv_source.normalize_arxiv_id("oai:arXiv.org:2607.10562") == "2607.10562"
    assert arxiv_source.normalize_arxiv_id("oai:arXiv.org:2607.10562v3") == "2607.10562"


def test_infer_arxiv_id_from_slug() -> None:
    assert arxiv_source.infer_arxiv_id_from_slug("2605.06614") == "2605.06614"
    assert arxiv_source.infer_arxiv_id_from_slug("2605.06614v2") == "2605.06614"
    assert arxiv_source.infer_arxiv_id_from_slug("hep-th-9901001") == "hep-th/9901001"
    assert arxiv_source.infer_arxiv_id_from_slug("demo-paper") == ""


def test_find_main_tex_prefers_single_matching_bbl(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "paper.tex").write_text("no document here", encoding="utf-8")
    (source / "paper.bbl").write_text("refs", encoding="utf-8")
    (source / "other.tex").write_text(r"\begin{document}other\end{document}", encoding="utf-8")

    assert arxiv_source.find_main_tex(source) == source / "paper.tex"


def test_extract_source_preserves_tarball(tmp_path: Path) -> None:
    archive_path = tmp_path / "source.tar"
    with tarfile.open(archive_path, "w") as archive:
        payload = b"\\begin{document}Hi\\end{document}"
        info = tarfile.TarInfo("main.tex")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))

    destination = tmp_path / "out"
    destination.mkdir()
    arxiv_source._extract_source(archive_path, destination)

    assert (destination / "main.tex").read_text(encoding="utf-8") == r"\begin{document}Hi\end{document}"


def test_download_source_retries_and_falls_back_to_export_mirror_on_ssl_eof(monkeypatch, tmp_path: Path) -> None:
    calls: list[str] = []
    sleeps: list[float] = []

    def fake_get(url: str, *args, **kwargs):
        calls.append(url)
        assert kwargs["headers"]["Connection"] == "close"
        assert "User-Agent" in kwargs["headers"]
        if len(calls) == 1:
            raise requests.exceptions.SSLError("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol")
        return FakeResponse(content=b"tar-bytes", headers={"Content-Length": "9"})

    monkeypatch.setattr(arxiv_source.ArxivThrottle, "acquire", lambda self: None)
    monkeypatch.setattr(arxiv_source.time, "sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr(arxiv_source.requests, "get", fake_get)
    settings = Settings(project_root=tmp_path, raw_dir=tmp_path / "raw", artifacts_dir=tmp_path / "artifacts")
    destination = tmp_path / "source.tar"

    arxiv_source._download_source_archive("2609.24972", destination, settings)

    assert calls == [
        "https://arxiv.org/e-print/2609.24972",
        "https://export.arxiv.org/e-print/2609.24972",
    ]
    assert len(sleeps) == 1
    assert destination.read_bytes() == b"tar-bytes"
    assert not destination.with_name("source.tar.part").exists()


def test_download_source_retries_on_incomplete_content_length(monkeypatch, tmp_path: Path) -> None:
    calls: list[str] = []

    def fake_get(url: str, *args, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            return FakeResponse(content=b"half", headers={"Content-Length": "10"})
        return FakeResponse(content=b"0123456789", headers={"Content-Length": "10"})

    monkeypatch.setattr(arxiv_source.ArxivThrottle, "acquire", lambda self: None)
    monkeypatch.setattr(arxiv_source.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(arxiv_source.requests, "get", fake_get)
    settings = Settings(project_root=tmp_path, raw_dir=tmp_path / "raw", artifacts_dir=tmp_path / "artifacts")
    destination = tmp_path / "source.tar"

    arxiv_source._download_source_archive("2609.24972", destination, settings)

    assert len(calls) == 2
    assert destination.read_bytes() == b"0123456789"


def test_download_source_does_not_retry_on_404(monkeypatch, tmp_path: Path) -> None:
    calls: list[str] = []

    def fake_get(url: str, *args, **kwargs):
        calls.append(url)
        return FakeResponse(status_code=404)

    monkeypatch.setattr(arxiv_source.ArxivThrottle, "acquire", lambda self: None)
    monkeypatch.setattr(arxiv_source.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(arxiv_source.requests, "get", fake_get)
    settings = Settings(project_root=tmp_path, raw_dir=tmp_path / "raw", artifacts_dir=tmp_path / "artifacts")
    destination = tmp_path / "source.tar"

    with pytest.raises(ArxivAPIError, match="arXiv source download failed"):
        arxiv_source._download_source_archive("2609.24972", destination, settings)

    assert len(calls) == 1
    assert not destination.exists()
    assert not destination.with_name("source.tar.part").exists()


def test_download_pdf_falls_back_to_export_mirror_and_cleans_part_on_failure(monkeypatch, tmp_path: Path) -> None:
    calls: list[str] = []

    def fake_get_succeed_on_mirror(url: str, *args, **kwargs):
        calls.append(url)
        if "export.arxiv.org" not in url:
            raise requests.exceptions.SSLError("EOF occurred in violation of protocol")
        return FakeResponse(content=b"%PDF-1.7", headers={"Content-Length": "8"})

    monkeypatch.setattr(arxiv_source.ArxivThrottle, "acquire", lambda self: None)
    monkeypatch.setattr(arxiv_source.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(arxiv_source.requests, "get", fake_get_succeed_on_mirror)
    settings = Settings(project_root=tmp_path, raw_dir=tmp_path / "raw", artifacts_dir=tmp_path / "artifacts")
    pdf_path = tmp_path / "paper.pdf"

    assert arxiv_source._download_pdf("2609.24972", pdf_path, settings) is True
    assert calls == [
        "https://arxiv.org/pdf/2609.24972",
        "https://export.arxiv.org/pdf/2609.24972",
    ]
    assert pdf_path.read_bytes() == b"%PDF-1.7"

    # Exhausted failures should return False without leaving a corrupted paper.pdf or .part file.
    failed_path = tmp_path / "failed.pdf"
    monkeypatch.setattr(
        arxiv_source.requests,
        "get",
        lambda *args, **kwargs: (_ for _ in ()).throw(requests.exceptions.SSLError("ssl eof")),
    )
    assert arxiv_source._download_pdf("2609.24972", failed_path, settings) is False
    assert not failed_path.exists()
    assert not failed_path.with_name("failed.pdf.part").exists()


def test_lookup_by_id_retries_transient_ssl_error(monkeypatch, tmp_path: Path) -> None:
    attempts = 0

    def fake_get(url: str, *args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise requests.exceptions.SSLError("unexpected eof")
        return FakeResponse(text=ATOM)

    monkeypatch.setattr(arxiv_source.ArxivThrottle, "acquire", lambda self: None)
    monkeypatch.setattr(arxiv_source.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(arxiv_source.requests, "get", fake_get)
    settings = Settings(project_root=tmp_path, raw_dir=tmp_path / "raw", artifacts_dir=tmp_path / "artifacts")

    candidate = arxiv_source.lookup_by_id("2401.12345", settings=settings)

    assert attempts == 2
    assert candidate.arxiv_id == "2401.12345"

