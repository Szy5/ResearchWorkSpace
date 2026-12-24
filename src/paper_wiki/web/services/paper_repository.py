from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

from filelock import FileLock
from pydantic import ValidationError

from paper_wiki.assets.lint import PaperLintReport, lint_paper
from paper_wiki.assets.models import AssetsManifest, PaperAssetMeta
from paper_wiki.assets.reader import AssetsReader
from paper_wiki.core.config import Settings, get_settings
from paper_wiki.core.models import PriorWorksDoc
from paper_wiki.core.validation import validate_slug
from paper_wiki.ingestion.agent.qa_agent import (
    DEFAULT_SESSION_ID,
    QAExchange,
    QAHistoryDoc,
    load_qa_history,
    save_qa_history,
    sync_qa_sessions,
)
from paper_wiki.ingestion.agent.sandbox import PaperSandbox
from paper_wiki.web.mappers import map_paper_meta
from paper_wiki.web.schemas.paper import PaperDetail, PaperListItem, SourceSnippetResponse

logger = logging.getLogger(__name__)


class PaperRepositoryError(Exception):
    """Base class for repository-level errors surfaced by the web API."""


class PaperNotFoundError(PaperRepositoryError):
    """Raised when a paper artifact cannot be found."""


class PaperConflictError(PaperRepositoryError):
    """Raised when optimistic locking detects a stale update."""


class PaperValidationError(PaperRepositoryError):
    """Raised when a requested paper update fails validation."""


class PaperRepository:
    """Filesystem-backed repository for v1 web paper review workflows."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.assets_reader = AssetsReader(self.settings)

    def list_papers(
        self, *, reviewed: bool | None = None, is_read: bool | None = None, query: str | None = None
    ) -> list[PaperListItem]:
        artifacts_dir = self.settings.resolved_artifacts_dir()
        if not artifacts_dir.exists():
            return []

        items: list[PaperListItem] = []
        for manifest_path in sorted(artifacts_dir.glob("*/manifest.json"), key=lambda path: path.parent.name):
            try:
                manifest = self._read_manifest_path(manifest_path)
            except Exception as exc:
                logger.warning("跳过不可读取的 manifest：%s, error=%s", manifest_path, exc)
                continue
            if is_read is not None and manifest.paper.is_read != is_read:
                continue
            if reviewed is not None and manifest.paper.reviewed is not reviewed:
                continue
            item = self._list_item(manifest, manifest_path.parent)
            if query and not self._matches_query(item, query):
                continue
            items.append(item)
        return items

    def get_paper(self, slug: str) -> PaperDetail:
        validate_slug(slug)
        try:
            bundle = self.assets_reader.load(slug)
        except FileNotFoundError as exc:
            raise PaperNotFoundError(str(exc)) from exc
        except ValueError as exc:
            raise PaperValidationError(str(exc)) from exc

        artifact_dir = bundle.artifact_dir
        meta = map_paper_meta(bundle.manifest.paper)
        updates: dict[str, str] = {}
        if not meta.arxiv_id:
            inferred_arxiv = self._effective_arxiv_id(bundle.manifest)
            if inferred_arxiv:
                updates["arxiv_id"] = inferred_arxiv
        effective_arxiv = updates.get("arxiv_id", meta.arxiv_id)
        if not meta.url and effective_arxiv:
            updates["url"] = f"https://arxiv.org/abs/{effective_arxiv}"
        if not meta.code_url:
            inferred_code = self._infer_code_url(slug)
            if inferred_code:
                updates["code_url"] = inferred_code
        if updates:
            meta = meta.model_copy(update=updates)
        summary_text = self._read_optional_text(artifact_dir / "summary.md")
        prior_works_payload = self._read_optional_json(artifact_dir / "prior_works.json")
        raw_dir = self.settings.resolved_raw_dir() / slug
        lint_report = lint_paper(
            bundle,
            raw_dir=raw_dir,
            summary=summary_text,
            prior_works=prior_works_payload,
        )
        return PaperDetail(
            slug=slug,
            updated_at=bundle.manifest.updated_at,
            meta=meta,
            summary=summary_text,
            prior_works=prior_works_payload,
            sci_pattern=self._read_optional_json(artifact_dir / "sci_pattern.json"),
            references_count=len(bundle.references.references),
            figures_count=len(bundle.figures.figures),
            sections_count=len(bundle.sections.sections),
            has_pdf=(raw_dir / "paper.pdf").is_file(),
            lint=lint_report,
        )

    def resolve_raw_pdf(self, slug: str) -> Path:
        validate_slug(slug)
        raw_root = (self.settings.resolved_raw_dir() / slug).resolve()
        pdf_path = (raw_root / "paper.pdf").resolve()
        try:
            pdf_path.relative_to(raw_root)
        except ValueError as exc:
            raise PaperValidationError("invalid pdf path") from exc
        if not pdf_path.is_file():
            raise PaperNotFoundError(f"raw paper.pdf does not exist for slug: {slug}")
        return pdf_path

    def lint_paper_by_slug(self, slug: str) -> PaperLintReport:
        validate_slug(slug)
        try:
            bundle = self.assets_reader.load(slug)
        except FileNotFoundError as exc:
            raise PaperNotFoundError(str(exc)) from exc
        except ValueError as exc:
            raise PaperValidationError(str(exc)) from exc
        return lint_paper(
            bundle,
            raw_dir=self.settings.resolved_raw_dir() / slug,
            summary=self._read_optional_text(bundle.artifact_dir / "summary.md"),
            prior_works=self._read_optional_json(bundle.artifact_dir / "prior_works.json"),
        )

    def read_source_snippet(
        self,
        slug: str,
        *,
        path: str,
        start_line: int = 1,
        end_line: int | None = None,
        context_padding: int = 5,
    ) -> SourceSnippetResponse:
        validate_slug(slug)
        artifact_dir = self.settings.resolved_artifacts_dir() / slug
        if not (artifact_dir / "manifest.json").is_file():
            raise PaperNotFoundError(f"assets manifest does not exist: {artifact_dir / 'manifest.json'}")
        sandbox = PaperSandbox(
            raw_dir=self.settings.resolved_raw_dir() / slug,
            artifact_dir=artifact_dir,
        )
        try:
            data = sandbox.read_snippet(
                path=path,
                start_line=start_line,
                end_line=end_line,
                context_padding=context_padding,
            )
        except FileNotFoundError as exc:
            raise PaperNotFoundError(str(exc)) from exc
        except ValueError as exc:
            raise PaperValidationError(str(exc)) from exc
        return SourceSnippetResponse.model_validate(data)

    def get_qa_history(self, slug: str) -> QAHistoryDoc:
        validate_slug(slug)
        artifact_dir = self.settings.resolved_artifacts_dir() / slug
        if not (artifact_dir / "manifest.json").is_file():
            raise PaperNotFoundError(f"assets manifest does not exist: {artifact_dir / 'manifest.json'}")
        return load_qa_history(artifact_dir, slug)

    def append_qa_exchange(self, slug: str, exchange: QAExchange) -> QAHistoryDoc:
        validate_slug(slug)
        artifact_dir = self.settings.resolved_artifacts_dir() / slug
        if not (artifact_dir / "manifest.json").is_file():
            raise PaperNotFoundError(f"assets manifest does not exist: {artifact_dir / 'manifest.json'}")
        with FileLock(str(artifact_dir / ".paper-wiki.lock")):
            doc = load_qa_history(artifact_dir, slug)
            if not (exchange.session_id or "").strip():
                exchange.session_id = DEFAULT_SESSION_ID
            doc.exchanges.append(exchange)
            if len(doc.exchanges) > 120:
                doc.exchanges = doc.exchanges[-120:]
            sync_qa_sessions(doc)
            save_qa_history(artifact_dir, doc)
            return doc

    def clear_qa_history(self, slug: str, *, session_id: str | None = None) -> QAHistoryDoc:
        validate_slug(slug)
        artifact_dir = self.settings.resolved_artifacts_dir() / slug
        if not (artifact_dir / "manifest.json").is_file():
            raise PaperNotFoundError(f"assets manifest does not exist: {artifact_dir / 'manifest.json'}")
        with FileLock(str(artifact_dir / ".paper-wiki.lock")):
            if session_id and session_id.strip():
                target = session_id.strip()
                doc = load_qa_history(artifact_dir, slug)
                doc.exchanges = [ex for ex in doc.exchanges if ex.session_id != target]
                doc.sessions = [s for s in doc.sessions if s.session_id != target]
                sync_qa_sessions(doc)
            else:
                doc = QAHistoryDoc(slug=slug, exchanges=[], sessions=[])
            save_qa_history(artifact_dir, doc)
            return doc

    def update_meta(self, slug: str, patch: dict[str, Any], *, expected_updated_at: str) -> PaperDetail:
        def mutate(manifest: AssetsManifest, artifact_dir: Path) -> None:
            values = manifest.paper.model_dump()
            values.update(patch)
            # `reviewed` is always server-derived from the two sub-flags, never
            # settable directly by the client (see meta_reviewed/prior_works_reviewed).
            values["reviewed"] = bool(values.get("meta_reviewed")) and bool(values.get("prior_works_reviewed"))
            manifest.paper = PaperAssetMeta.model_validate(values)

        self._mutate_manifest(slug, expected_updated_at=expected_updated_at, mutate=mutate)
        return self.get_paper(slug)

    def update_summary(self, slug: str, summary: str, *, expected_updated_at: str) -> PaperDetail:
        def mutate(manifest: AssetsManifest, artifact_dir: Path) -> None:
            self._write_text_atomic(artifact_dir / "summary.md", summary.rstrip() + "\n")

        self._mutate_manifest(slug, expected_updated_at=expected_updated_at, mutate=mutate)
        return self.get_paper(slug)

    def update_prior_works(
        self,
        slug: str,
        prior_works_payload: dict[str, Any],
        *,
        expected_updated_at: str,
    ) -> PaperDetail:
        try:
            doc = PriorWorksDoc.model_validate(prior_works_payload)
        except ValidationError as exc:
            raise PaperValidationError(str(exc)) from exc

        def mutate(manifest: AssetsManifest, artifact_dir: Path) -> None:
            self._write_text_atomic(
                artifact_dir / "prior_works.json",
                doc.model_dump_json(indent=2) + "\n",
            )

        self._mutate_manifest(slug, expected_updated_at=expected_updated_at, mutate=mutate)
        return self.get_paper(slug)

    def mark_blog_html_generated(self, slug: str, html_path: str) -> PaperDetail:
        """Record a successful ``cursor_render.render_blog_html()`` result in manifest.json.

        This runs from a background job after the render succeeds, not from a
        user-editable PATCH endpoint, so unlike update_meta/update_summary/
        update_prior_works it does not take an ``expected_updated_at`` — there is
        no "stale tab" to guard against, it simply wins on write.
        """
        validate_slug(slug)
        artifact_dir = self.settings.resolved_artifacts_dir() / slug
        manifest_path = artifact_dir / "manifest.json"
        if not manifest_path.is_file():
            raise PaperNotFoundError(f"assets manifest does not exist: {manifest_path}")

        lock = FileLock(str(artifact_dir / ".paper-wiki.lock"))
        with lock:
            manifest = self._read_manifest_path(manifest_path)
            try:
                values = manifest.paper.model_dump()
                values["blog_html_path"] = html_path
                values["blog_html_generated_at"] = self._now()
                manifest.paper = PaperAssetMeta.model_validate(values)
            except ValidationError as exc:
                raise PaperValidationError(str(exc)) from exc
            manifest.updated_at = self._now()
            self._write_json_atomic(manifest_path, manifest.model_dump(mode="json"))

        return self.get_paper(slug)

    def change_tags(self, slugs: list[str], *, add: list[str], remove: list[str]) -> list[PaperListItem]:
        def merge(paper: PaperAssetMeta) -> dict[str, Any]:
            tags = [tag for tag in paper.tags if tag not in remove]
            tags.extend(tag for tag in add if tag not in tags)
            return {"tags": tags}

        return self._change_library_metadata(slugs, merge)

    def set_read(self, slugs: list[str], *, is_read: bool) -> list[PaperListItem]:
        return self._change_library_metadata(slugs, lambda _: {"is_read": is_read})

    def _change_library_metadata(
        self, slugs: list[str], changes: Callable[[PaperAssetMeta], dict[str, Any]]
    ) -> list[PaperListItem]:
        """Merge a narrow update into each latest manifest under its normal write lock."""
        root = self.settings.resolved_artifacts_dir()
        paths = [root / validate_slug(slug) / "manifest.json" for slug in dict.fromkeys(slugs)]
        for path in paths:
            if not path.is_file():
                raise PaperNotFoundError(f"assets manifest does not exist: {path}")

        results = []
        for path in paths:
            with FileLock(str(path.parent / ".paper-wiki.lock")):
                manifest = self._read_manifest_path(path)
                updated = PaperAssetMeta.model_validate({**manifest.paper.model_dump(), **changes(manifest.paper)})
                if updated != manifest.paper:
                    manifest.paper = updated
                    manifest.updated_at = self._now()
                    self._write_json_atomic(path, manifest.model_dump(mode="json"))
                results.append(self._list_item(manifest, path.parent))
        return results

    def set_reviewed(self, slugs: list[str], *, reviewed: bool) -> list[PaperDetail]:
        """Set both review gates for a management-page batch operation."""
        results: list[PaperDetail] = []
        for slug in dict.fromkeys(slugs):
            validate_slug(slug)
            artifact_dir = self.settings.resolved_artifacts_dir() / slug
            manifest_path = artifact_dir / "manifest.json"
            if not manifest_path.is_file():
                raise PaperNotFoundError(f"assets manifest does not exist: {manifest_path}")
            lock = FileLock(str(artifact_dir / ".paper-wiki.lock"))
            with lock:
                manifest = self._read_manifest_path(manifest_path)
                values = manifest.paper.model_dump()
                values.update(
                    reviewed=reviewed,
                    meta_reviewed=reviewed,
                    prior_works_reviewed=reviewed,
                )
                try:
                    manifest.paper = PaperAssetMeta.model_validate(values)
                except ValidationError as exc:
                    raise PaperValidationError(str(exc)) from exc
                manifest.updated_at = self._now()
                self._write_json_atomic(manifest_path, manifest.model_dump(mode="json"))
            results.append(self.get_paper(slug))
        return results

    def resolve_artifact_file(self, slug: str, relative_path: str) -> Path:
        validate_slug(slug)
        clean_path = Path(relative_path)
        if clean_path.is_absolute() or ".." in clean_path.parts or relative_path.strip() in {"", ".", ".."}:
            raise PaperValidationError("file path must be relative and stay inside the artifact directory")

        artifact_dir = (self.settings.resolved_artifacts_dir() / slug).resolve()
        candidates = [(artifact_dir / clean_path).resolve()]
        if clean_path.parts and clean_path.parts[0] == "figures":
            candidates.append((artifact_dir / "assets" / clean_path).resolve())

        for candidate in candidates:
            try:
                candidate.relative_to(artifact_dir)
            except ValueError as exc:
                raise PaperValidationError("file path must stay inside the artifact directory") from exc
            if candidate.is_file():
                return candidate

        raise PaperNotFoundError(f"artifact file does not exist: {relative_path}")

    def _mutate_manifest(self, slug: str, *, expected_updated_at: str, mutate: Any) -> None:
        validate_slug(slug)
        artifact_dir = self.settings.resolved_artifacts_dir() / slug
        manifest_path = artifact_dir / "manifest.json"
        if not manifest_path.is_file():
            raise PaperNotFoundError(f"assets manifest does not exist: {manifest_path}")

        lock = FileLock(str(artifact_dir / ".paper-wiki.lock"))
        with lock:
            try:
                manifest = self._read_manifest_path(manifest_path)
            except ValidationError as exc:
                raise PaperValidationError(str(exc)) from exc
            if manifest.updated_at != expected_updated_at:
                raise PaperConflictError(
                    f"manifest was updated by another writer: expected {expected_updated_at}, "
                    f"actual {manifest.updated_at}"
                )
            try:
                mutate(manifest, artifact_dir)
                manifest.updated_at = self._now()
                self._write_json_atomic(manifest_path, manifest.model_dump(mode="json"))
            except ValidationError as exc:
                raise PaperValidationError(str(exc)) from exc

    def _list_item(self, manifest: AssetsManifest, artifact_dir: Path) -> PaperListItem:
        sci_pattern = self._read_optional_json(artifact_dir / "sci_pattern.json") or {}
        package = self._read_optional_json(artifact_dir / "wechat" / "package.json") or {}
        if not isinstance(package, dict):
            package = {}
        published = package.get("published_at")
        return PaperListItem(
            arxiv_id=self._effective_arxiv_id(manifest),
            created_at=manifest.created_at,
            summary_preview=self._summary_preview(artifact_dir, package),
            tags=manifest.paper.tags,
            slug=manifest.slug,
            title=manifest.paper.title or manifest.slug,
            authors=manifest.paper.authors,
            abstract=manifest.paper.abstract,
            year=manifest.paper.year,
            venue=manifest.paper.venue,
            is_read=manifest.paper.is_read,
            reviewed=manifest.paper.reviewed,
            updated_at=manifest.updated_at,
            has_summary=(artifact_dir / "summary.md").is_file(),
            has_prior_works=(artifact_dir / "prior_works.json").is_file(),
            has_sci_pattern=(artifact_dir / "sci_pattern.json").is_file(),
            primary_pattern=str(sci_pattern.get("primary_pattern") or ""),
            primary_pattern_name=str(sci_pattern.get("primary_pattern_name") or ""),
            wechat_published_at=published.strip() if isinstance(published, str) and published.strip() else None,
        )

    def _effective_arxiv_id(self, manifest: AssetsManifest) -> str:
        if manifest.paper.arxiv_id.strip():
            return manifest.paper.arxiv_id.strip()
        from paper_wiki.discovery.sources.arxiv_source import infer_arxiv_id_from_slug

        return infer_arxiv_id_from_slug(manifest.slug)

    def _infer_code_url(self, slug: str) -> str:
        raw_dir = self.settings.resolved_raw_dir() / slug
        if not raw_dir.is_dir():
            return ""
        try:
            from paper_wiki.ingestion.latex_parser import LaTeXParser

            return LaTeXParser().extract_code_url(raw_dir)
        except Exception:
            return ""

    @staticmethod
    def _summary_preview(artifact_dir: Path, package: dict[str, Any]) -> str:
        """Expose a short, searchable reading cue without shipping entire notes."""
        headline = str(package.get("title") or "").strip()
        digest = str(package.get("digest") or "").strip()
        if not digest:
            try:
                with (artifact_dir / "summary.md").open(encoding="utf-8", errors="replace") as note:
                    for line in note.read(1200).splitlines():
                        text = line.strip().lstrip("> ").replace("**", "").removeprefix("一句话导读：")
                        if text and not text.startswith(("#", "![", "<", "---")):
                            digest = text
                            break
            except OSError:
                pass
        return " · ".join(filter(None, (headline, digest)))[:240]


    def _matches_query(self, item: PaperListItem, query: str) -> bool:
        needle = query.casefold().strip()
        haystack = " ".join(
            [
                item.slug,
                item.arxiv_id,
                " ".join(item.tags),
                item.title,
                item.abstract,
                item.summary_preview,
                item.venue,
                " ".join(item.authors),
                item.primary_pattern,
                item.primary_pattern_name,
            ]
        ).casefold()
        return needle in haystack

    def _read_manifest_path(self, manifest_path: Path) -> AssetsManifest:
        return AssetsManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))

    def _read_optional_text(self, path: Path) -> str:
        if not path.is_file():
            return ""
        return path.read_text(encoding="utf-8")

    def _read_optional_json(self, path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_text_atomic(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(path.suffix + ".tmp")
        tmp_path.write_text(content, encoding="utf-8")
        tmp_path.replace(path)

    def _write_json_atomic(self, path: Path, payload: dict[str, Any]) -> None:
        self._write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()
