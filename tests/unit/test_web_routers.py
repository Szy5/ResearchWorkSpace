from __future__ import annotations

from pathlib import Path
import time

from fastapi.testclient import TestClient

from paper_wiki.core.config import Settings
from paper_wiki.publishing.models import WeChatDraftResult
from paper_wiki.web.app import create_app

from test_web_paper_repository import _write_demo_artifact


def _poll_job(client: TestClient, job_id: str) -> dict:
    job = {}
    for _ in range(50):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"succeeded", "failed"}:
            break
        time.sleep(0.1)
    return job


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        project_root=tmp_path,
        raw_dir=tmp_path / "raw",
        artifacts_dir=tmp_path / "artifacts",
        prompts_dir=Path("prompts"),
        api_key="test",
        wechat_appid="appid",
        wechat_secret="secret",
    )


def test_web_routes_list_detail_and_conflict(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())

    with TestClient(create_app(settings=settings)) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        papers = client.get("/api/papers").json()
        assert papers[0]["slug"] == "demo-paper"

        detail = client.get("/api/papers/demo-paper").json()
        assert detail["meta"]["title"] == "Demo Paper"

        conflict = client.patch(
            "/api/papers/demo-paper/meta",
            json={"expected_updated_at": "stale", "reviewed": True},
        )
        assert conflict.status_code == 409


def test_web_routes_publish_wechat(monkeypatch, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())

    def fake_publish(settings: Settings, options, *, client=None) -> WeChatDraftResult:
        return WeChatDraftResult(
            slug=options.slug,
            title=options.title or "Demo",
            media_id="media-1",
            html_path=settings.resolved_artifacts_dir() / options.slug / options.html_path,
            thumb_media_id="thumb-1",
            uploaded_image_count=0,
        )

    monkeypatch.setattr("paper_wiki.web.routers.publish.publish_artifact_html_to_wechat", fake_publish)

    with TestClient(create_app(settings=settings)) as client:
        response = client.post(
            "/api/papers/demo-paper/publish/wechat",
            json={"html_path": "blog.html", "title": "Demo Draft"},
        )

    assert response.status_code == 200
    assert response.json()["media_id"] == "media-1"


def test_web_routes_render_blog_html_succeeds_and_records_manifest(monkeypatch, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())

    def fake_render(slug: str, settings: Settings, *, theme: str | None = None) -> Path:
        assert theme == "摸鱼绿"
        html_path = settings.resolved_artifacts_dir() / slug / "summary.html"
        html_path.write_text("<section>ok</section>", encoding="utf-8")
        return html_path

    monkeypatch.setattr("paper_wiki.web.routers.publish.render_blog_html", fake_render)

    with TestClient(create_app(settings=settings)) as client:
        response = client.post(
            "/api/papers/demo-paper/blog/render-html",
            json={"theme": "摸鱼绿"},
        )
        assert response.status_code == 202
        job = _poll_job(client, response.json()["job_id"])
        assert job["status"] == "succeeded"
        assert job["result"]["html_path"] == "summary.html"

        detail = client.get("/api/papers/demo-paper").json()
        assert detail["meta"]["blog_html_path"] == "summary.html"
        assert detail["meta"]["blog_html_generated_at"] is not None


def test_web_routes_render_blog_html_reports_failure(monkeypatch, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())

    def fake_render(slug: str, settings: Settings, *, theme: str | None = None) -> Path:
        from paper_wiki.publishing.exceptions import CursorRenderError

        raise CursorRenderError("summary.md 不存在")

    monkeypatch.setattr("paper_wiki.web.routers.publish.render_blog_html", fake_render)

    with TestClient(create_app(settings=settings)) as client:
        response = client.post("/api/papers/demo-paper/blog/render-html", json={})
        assert response.status_code == 202
        job = _poll_job(client, response.json()["job_id"])
        assert job["status"] == "failed"
        assert "summary.md" in job["error"]


def test_web_routes_reject_invalid_ingest_target(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())

    with TestClient(create_app(settings=settings)) as client:
        response = client.post(
            "/api/papers/demo-paper/ingest",
            json={"only": ["not-a-target"], "overwrite": True},
        )

    assert response.status_code == 422


def test_web_routes_serve_artifact_files(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())

    with TestClient(create_app(settings=settings)) as client:
        response = client.get("/api/papers/demo-paper/files/assets/figures/demo.png")
        fallback = client.get("/api/papers/demo-paper/files/figures/demo.png")
        traversal = client.get("/api/papers/demo-paper/files/../manifest.json")

    assert response.status_code == 200
    assert response.content == b"demo-image"
    assert fallback.status_code == 200
    assert fallback.content == b"demo-image"
    assert traversal.status_code in {400, 404}


def test_batch_tags_merge_into_latest_papers_and_preserve_reviews(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    for slug in ("first", "second"):
        _write_demo_artifact(settings.resolved_artifacts_dir(), slug)

    with TestClient(create_app(settings=settings)) as client:
        endpoint = "/api/papers/batch-tags"
        client.post("/api/papers/batch-review", json={"slugs": ["first"], "reviewed": True})
        first = client.post(endpoint, json={"slugs": ["first"], "add": ["待读", " NLP ", "NLP"]}).json()[0]
        assert first["tags"] == ["待读", "NLP"]
        assert first["created_at"] == "2026-07-14T00:00:00+00:00"
        payload = {"slugs": ["first", "first", "second"], "add": ["KG QA"], "remove": ["待读"]}
        saved = client.post(endpoint, json=payload).json()
        assert [p["tags"] for p in saved] == [["NLP", "KG QA"], ["KG QA"]]
        assert [p["reviewed"] for p in saved] == [True, False]
        assert client.post(endpoint, json=payload).json() == saved
        assert client.get("/api/papers/first").json()["meta"]["tags"] == ["NLP", "KG QA"]
        assert client.get("/api/papers", params={"q": "nlp"}).json() == saved[:1]
        assert client.patch("/api/papers/first/meta", json={
            "expected_updated_at": first["updated_at"], "tags": [],
        }).status_code == 409


def test_batch_tags_preflight_prevents_writes_for_bad_requests(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())
    with TestClient(create_app(settings=settings)) as client:
        endpoint = "/api/papers/batch-tags"
        for changes in ({}, {"add": ["  "]}, {"add": ["x" * 41]}, {"add": ["a"], "remove": [" a"]}):
            assert client.post(endpoint, json={"slugs": ["demo-paper"], **changes}).status_code == 422
        for slug in ("missing", "../other"):
            response = client.post(endpoint, json={"slugs": ["demo-paper", slug], "add": ["new"]})
            assert response.status_code in {400, 404, 422}
        assert client.get("/api/papers").json()[0]["tags"] == []


def test_web_routes_batch_review(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_demo_artifact(settings.resolved_artifacts_dir())

    with TestClient(create_app(settings=settings)) as client:
        response = client.post(
            "/api/papers/batch-review",
            json={"slugs": ["demo-paper"], "reviewed": True},
        )

    assert response.status_code == 200
    assert response.json()[0]["meta"]["reviewed"] is True


def test_markdown_upload_render_and_background_publish(monkeypatch, tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    def fake_publish(settings: Settings, options, *, client=None) -> WeChatDraftResult:
        return WeChatDraftResult(
            slug=options.slug,
            title=options.title or "Demo",
            media_id="markdown-media-1",
            html_path=settings.resolved_artifacts_dir() / options.slug / options.html_path,
            thumb_media_id="thumb-1",
            uploaded_image_count=0,
        )

    monkeypatch.setattr(
        "paper_wiki.web.routers.markdown_publishing.publish_artifact_html_to_wechat",
        fake_publish,
    )

    with TestClient(create_app(settings=settings)) as client:
        rendered = client.post(
            "/api/publishing/markdown/render",
            files={"file": ("demo.md", b"# Demo\n\n## Part\n\nContent", "text/markdown")},
            data={"theme": "摸鱼绿"},
        )
        assert rendered.status_code == 200
        document = rendered.json()
        assert document["title"] == "Demo"
        assert "<section" in document["html"]

        preview = client.get(f"/api/publishing/markdown/{document['document_id']}/preview")
        assert preview.status_code == 200
        assert "Content" in preview.text

        submitted = client.post(
            f"/api/publishing/markdown/{document['document_id']}/publish",
            json={"title": "Demo Draft", "thumb_media_id": "thumb-1"},
        )
        assert submitted.status_code == 202
        job = _poll_job(client, submitted.json()["job_id"])

    assert job["status"] == "succeeded"
    assert job["result"]["media_id"] == "markdown-media-1"


def test_read_status_is_independent_idempotent_and_filterable(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    for slug in ("first", "second"):
        _write_demo_artifact(settings.resolved_artifacts_dir(), slug)
    with TestClient(create_app(settings=settings)) as client:
        endpoint = "/api/papers/batch-read"
        assert len(client.get("/api/papers?is_read=false").json()) == 2
        client.post("/api/papers/batch-review", json={"slugs": ["first"], "reviewed": True})
        client.post("/api/papers/batch-tags", json={"slugs": ["first"], "add": ["RAG"]})
        assert client.post(endpoint, json={"slugs": ["first", "missing"], "is_read": True}).status_code == 404
        assert not client.get("/api/papers?is_read=true").json()
        payload = {"slugs": ["first", "first", "second"], "is_read": True}
        saved = client.post(endpoint, json=payload).json()
        assert [p["is_read"] for p in saved] == [True, True]
        assert [p["reviewed"] for p in saved] == [True, False]
        assert saved[0]["tags"] == ["RAG"]
        assert client.post(endpoint, json=payload).json() == saved
        assert client.get("/api/papers?is_read=true&reviewed=false").json() == saved[1:]
        assert client.get("/api/papers/first").json()["meta"]["is_read"]
        updated = client.patch("/api/papers/first/meta", json={
            "expected_updated_at": saved[0]["updated_at"], "is_read": False,
        }).json()["meta"]
        assert not updated["is_read"] and updated["reviewed"]
        assert client.post(endpoint, json={"slugs": ["first"], "is_read": "yes"}).status_code == 422


def test_qa_catalog_filters_gateway_models_caches_and_rejects_unknown(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from paper_wiki.web.services import qa_models

    settings = _settings(tmp_path).model_copy(update={
        "model_name": "claude-sonnet-4-6", "base_url": "https://api.key77qiqi.xyz/v1",
    })
    _write_demo_artifact(settings.resolved_artifacts_dir())
    build = MagicMock()
    upstream = build.return_value.with_options.return_value.__enter__.return_value.models.list
    upstream.return_value.data = [SimpleNamespace(id=name) for name in (
        "gpt-image-2", "claude-sonnet-4-6", "gemini-2.5-flash", "gpt-4.1-mini",
        "gpt-4.1-mini", "gemini-3.6-flash", "gpt-new-untested", "unrelated",
    )]
    monkeypatch.setattr(qa_models, "_build_openai_client", build)
    app = create_app(settings=settings)
    with TestClient(app) as client:
        result = client.get("/api/papers/qa/models").json()
        assert result == {
            "default": "claude-sonnet-4-6", "stale": False,
            "models": ["claude-sonnet-4-6", "gemini-2.5-flash", "gpt-4.1-mini"],
        }
        bad = client.post("/api/papers/demo-paper/ask", json={"question": "test", "model": "gpt-image-2"})
        assert bad.status_code == 400
        upstream.assert_called_once()
        upstream.side_effect = ValueError("sensitive upstream message")
        app.state.qa_models._expires = 0
        assert client.get("/api/papers/qa/models").json() == {**result, "stale": True}
    with TestClient(create_app(settings=settings)) as client:
        assert client.get("/api/papers/qa/models").json() == {
            "default": "claude-sonnet-4-6", "stale": True, "models": ["claude-sonnet-4-6"],
        }
