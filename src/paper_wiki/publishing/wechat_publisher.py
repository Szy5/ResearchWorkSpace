from __future__ import annotations

from pathlib import Path

from paper_wiki.core import progress
from paper_wiki.core.config import Settings
from paper_wiki.publishing.wechat_limits import DIGEST_LIMIT, fit_wechat_length
from paper_wiki.publishing.artifact_html import resolve_artifact_html
from paper_wiki.publishing.cover_generator import default_wechat_title, generate_wechat_cover
from paper_wiki.publishing.exceptions import HTMLValidationError, WeChatConfigError
from paper_wiki.publishing.html_processor import replace_local_images
from paper_wiki.publishing.models import WeChatDraftOptions, WeChatDraftResult
from paper_wiki.publishing.wechat_client import WeChatClient


def _derive_title(html_path: Path) -> str:
    title = html_path.stem
    if len(title) > 64:
        return title[:64]
    return title


def _resolve_optional_path(path: Path | None, *, project_root: Path, artifact_dir: Path) -> Path | None:
    if path is None:
        return None
    candidates = []
    if path.is_absolute():
        candidates.append(path)
    else:
        candidates.extend([artifact_dir / path, project_root / path])

    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved.exists():
            return resolved
    return candidates[0].resolve()


def _write_rendered_html(artifact_dir: Path, source_html: Path, content: str) -> Path:
    rendered_path = artifact_dir / f"{source_html.stem}_wechat_rendered.html"
    rendered_path.write_text(content, encoding="utf-8")
    return rendered_path


def _resolve_cover_path(
    settings: Settings,
    options: WeChatDraftOptions,
    *,
    artifact_dir: Path,
    title: str,
) -> Path | None:
    """Prefer an explicit upload; otherwise auto-generate a title cover."""
    project_root = settings.project_root.resolve()
    explicit = _resolve_optional_path(
        options.cover_path,
        project_root=project_root,
        artifact_dir=artifact_dir,
    )
    if explicit is not None and explicit.exists() and explicit.is_file():
        return explicit

    auto_cover = artifact_dir / f"{Path(options.html_path).stem}_wechat_cover.jpg"
    try:
        return generate_wechat_cover(title, auto_cover)
    except OSError:
        # Fall back to the shared env default when Pillow/fonts cannot write.
        fallback = _resolve_optional_path(
            settings.wechat_cover_path,
            project_root=project_root,
            artifact_dir=artifact_dir,
        )
        if fallback is not None and fallback.exists() and fallback.is_file():
            return fallback
        raise


def publish_html_file_to_wechat(
    settings: Settings,
    *,
    html_path: Path,
    slug: str,
    title: str | None = None,
    author: str | None = None,
    digest: str | None = None,
    cover_path: Path | None = None,
    thumb_media_id: str | None = None,
    save_rendered: bool = False,
    client: WeChatClient | None = None,
) -> WeChatDraftResult:
    """Upload local images and create a WeChat draft from any validated local HTML file."""
    resolved_html = html_path.resolve()
    if not resolved_html.is_file():
        raise HTMLValidationError(f"HTML file does not exist: {resolved_html}")
    content = resolved_html.read_text(encoding="utf-8")
    if not content.strip():
        raise HTMLValidationError(f"HTML file is empty: {resolved_html}")

    if not settings.wechat_appid or not settings.wechat_secret:
        raise WeChatConfigError("WeChat credentials are missing: WECHAT_APPID and WECHAT_SECRET")

    artifact_dir = resolved_html.parent
    resolved_title = default_wechat_title(title or _derive_title(resolved_html))
    resolved_thumb_id = thumb_media_id or settings.wechat_thumb_media_id
    resolved_cover_path: Path | None = None
    if not resolved_thumb_id:
        draft_opts = WeChatDraftOptions(
            slug=slug,
            html_path=resolved_html.name,
            title=resolved_title,
            author=author,
            digest=digest,
            cover_path=cover_path,
            thumb_media_id=thumb_media_id,
            save_rendered=save_rendered,
        )
        resolved_cover_path = _resolve_cover_path(
            settings,
            draft_opts,
            artifact_dir=artifact_dir,
            title=resolved_title,
        )
        if resolved_cover_path is None or not resolved_cover_path.exists() or not resolved_cover_path.is_file():
            raise WeChatConfigError("cover image or thumb_media_id is required to create a WeChat draft")

    wechat_client = client or WeChatClient(
        settings.wechat_appid,
        settings.wechat_secret,
        timeout=settings.wechat_request_timeout_seconds,
        proxy=settings.wechat_proxy,
    )

    with progress.step("upload_cover", "上传封面", external="微信 API"):
        if not resolved_thumb_id:
            assert resolved_cover_path is not None
            resolved_thumb_id = wechat_client.upload_permanent_image(resolved_cover_path)

    with progress.step("upload_images", "上传正文图片", external="微信 API"):
        processed = replace_local_images(
            content,
            html_file=resolved_html,
            upload_image=wechat_client.upload_article_image,
        )
    if not processed.content.strip():
        raise HTMLValidationError("processed HTML content is empty")

    rendered_html_path = None
    if save_rendered:
        rendered_html_path = _write_rendered_html(artifact_dir, resolved_html, processed.content)

    resolved_author = author if author is not None else settings.wechat_author
    with progress.step("create_draft", "创建草稿", external="微信 API"):
        payload = wechat_client.create_draft(
            title=resolved_title,
            content=processed.content,
            thumb_media_id=resolved_thumb_id,
            author=resolved_author,
            digest=fit_wechat_length(digest, DIGEST_LIMIT) if digest else None,
        )

    return WeChatDraftResult(
        slug=slug,
        title=resolved_title,
        media_id=str(payload["media_id"]),
        html_path=resolved_html,
        thumb_media_id=resolved_thumb_id,
        uploaded_image_count=processed.uploaded_image_count,
        rendered_html_path=rendered_html_path,
    )


def publish_artifact_html_to_wechat(
    settings: Settings,
    options: WeChatDraftOptions,
    *,
    client: WeChatClient | None = None,
) -> WeChatDraftResult:
    artifact = resolve_artifact_html(settings.resolved_artifacts_dir(), options.slug, options.html_path)
    return publish_html_file_to_wechat(
        settings,
        html_path=artifact.html_path,
        slug=options.slug,
        title=options.title,
        author=options.author,
        digest=options.digest,
        cover_path=options.cover_path,
        thumb_media_id=options.thumb_media_id,
        save_rendered=options.save_rendered,
        client=client,
    )
