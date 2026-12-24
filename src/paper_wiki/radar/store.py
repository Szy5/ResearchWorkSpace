from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3

from paper_wiki.radar.exceptions import RadarError
from paper_wiki.radar.models import RadarPaper, RadarWeekSummary, WeeklyRadarAnalysis

ISO_WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$")
ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def current_iso_week_id(today: date | None = None) -> str:
    """Return ISO week ID (e.g. '2026-W50') for the given date (defaults to UTC today)."""
    ref = today or datetime.now(timezone.utc).date()
    iso_year, iso_week, _ = ref.isocalendar()
    return f"{iso_year:04d}-W{iso_week:02d}"


def resolve_week_window(week_id: str | None = None, *, today: date | None = None) -> tuple[str, date, date]:
    """Resolve an ISO week ('YYYY-Www') or calendar date ('YYYY-MM-DD') to (week_id, monday_date, sunday_date)."""
    raw = (week_id or current_iso_week_id(today)).strip()
    date_match = ISO_DATE_RE.fullmatch(raw)
    if date_match:
        try:
            chosen = date(int(date_match.group(1)), int(date_match.group(2)), int(date_match.group(3)))
        except ValueError as exc:
            raise RadarError(f"Invalid calendar date: '{raw}' ({exc})") from exc
        resolved = current_iso_week_id(chosen)
    else:
        resolved = raw.upper()
    match = ISO_WEEK_RE.fullmatch(resolved)
    if not match:
        raise RadarError(f"Invalid week or date format: '{raw}'. Expected YYYY-MM-DD or YYYY-Www.")
    year = int(match.group(1))
    week_num = int(match.group(2))
    try:
        monday = date.fromisocalendar(year, week_num, 1)
        sunday = date.fromisocalendar(year, week_num, 7)
    except ValueError as exc:
        raise RadarError(f"Invalid ISO week date: '{resolved}' ({exc})") from exc
    return resolved, monday, sunday


def shift_week_id(week_id: str, delta_weeks: int) -> str:
    """Shift an ISO week_id forward or backward by delta_weeks."""
    _, monday, _ = resolve_week_window(week_id)
    target = monday + timedelta(days=7 * delta_weeks)
    return current_iso_week_id(target)


def previous_week_ids(week_id: str, count: int) -> list[str]:
    """Return up to `count` immediately preceding ISO week IDs (newest first)."""
    return [shift_week_id(week_id, -step) for step in range(1, max(0, count) + 1)]


class RadarStore:
    """Zero-server local storage for weekly radar data (SQLite + immutable per-week artifacts)."""

    def __init__(self, radar_dir: Path) -> None:
        self.radar_dir = radar_dir.resolve()
        self.weeks_dir = self.radar_dir / "weeks"
        self.db_path = self.radar_dir / "radar.db"
        self.radar_dir.mkdir(parents=True, exist_ok=True)
        self.weeks_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def week_dir(self, week_id: str) -> Path:
        path = self.weeks_dir / week_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def papers_path(self, week_id: str) -> Path:
        return self.week_dir(week_id) / "papers.json"

    def analysis_path(self, week_id: str) -> Path:
        return self.week_dir(week_id) / "analysis.json"

    def report_path(self, week_id: str) -> Path:
        return self.week_dir(week_id) / "weekly_report.md"

    def charts_dir(self, week_id: str) -> Path:
        path = self.week_dir(week_id) / "charts"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS weekly_runs (
                    week_id TEXT PRIMARY KEY,
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    categories_json TEXT NOT NULL,
                    total_papers INTEGER NOT NULL DEFAULT 0,
                    industry_hit_count INTEGER NOT NULL DEFAULT 0,
                    academic_hit_count INTEGER NOT NULL DEFAULT 0,
                    hf_hit_count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS week_papers (
                    week_id TEXT NOT NULL,
                    arxiv_id TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    primary_category TEXT NOT NULL DEFAULT '',
                    categories_json TEXT NOT NULL DEFAULT '[]',
                    title TEXT NOT NULL,
                    abstract TEXT NOT NULL DEFAULT '',
                    track TEXT NOT NULL DEFAULT 'Other',
                    hf_upvotes INTEGER NOT NULL DEFAULT 0,
                    code_count INTEGER NOT NULL DEFAULT 0,
                    industry_labs_json TEXT NOT NULL DEFAULT '[]',
                    academic_groups_json TEXT NOT NULL DEFAULT '[]',
                    jev_quality REAL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (week_id, arxiv_id)
                );

                CREATE INDEX IF NOT EXISTS idx_week_papers_week ON week_papers(week_id);
                CREATE INDEX IF NOT EXISTS idx_week_papers_arxiv ON week_papers(arxiv_id);
                """
            )

    def save_week_papers(
        self,
        week_id: str,
        start_date: date,
        end_date: date,
        categories: list[str],
        papers: list[RadarPaper],
    ) -> Path:
        """Persist a week's normalized papers atomically to JSON and upsert into SQLite."""
        path = self.papers_path(week_id)
        payload = {
            "week_id": week_id,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "categories": categories,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "papers": [paper.model_dump(mode="json") for paper in papers],
        }
        self._write_json_atomic(path, payload)

        now_iso = datetime.now(timezone.utc).isoformat()
        industry_hits = sum(1 for p in papers if p.matched_industry_labs)
        academic_hits = sum(1 for p in papers if p.matched_academic_groups)
        hf_hits = sum(1 for p in papers if p.hf_upvotes > 0)

        with self._connect() as conn:
            conn.execute("DELETE FROM week_papers WHERE week_id = ?", (week_id,))
            conn.executemany(
                """
                INSERT INTO week_papers (
                    week_id, arxiv_id, version, primary_category, categories_json,
                    title, abstract, track, hf_upvotes, code_count,
                    industry_labs_json, academic_groups_json, jev_quality, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        week_id,
                        p.arxiv_id,
                        p.version,
                        p.primary_category,
                        json.dumps(p.categories, ensure_ascii=False),
                        p.title,
                        p.abstract,
                        p.track,
                        p.hf_upvotes,
                        len(p.code_urls),
                        json.dumps(p.matched_industry_labs, ensure_ascii=False),
                        json.dumps(p.matched_academic_groups, ensure_ascii=False),
                        p.jev_quality,
                        json.dumps(p.model_dump(mode="json"), ensure_ascii=False),
                    )
                    for p in papers
                ],
            )
            conn.execute(
                """
                INSERT INTO weekly_runs (
                    week_id, start_date, end_date, categories_json,
                    total_papers, industry_hit_count, academic_hit_count, hf_hit_count, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(week_id) DO UPDATE SET
                    start_date = excluded.start_date,
                    end_date = excluded.end_date,
                    categories_json = excluded.categories_json,
                    total_papers = excluded.total_papers,
                    industry_hit_count = excluded.industry_hit_count,
                    academic_hit_count = excluded.academic_hit_count,
                    hf_hit_count = excluded.hf_hit_count,
                    updated_at = excluded.updated_at
                """,
                (
                    week_id,
                    start_date.isoformat(),
                    end_date.isoformat(),
                    json.dumps(categories, ensure_ascii=False),
                    len(papers),
                    industry_hits,
                    academic_hits,
                    hf_hits,
                    now_iso,
                ),
            )
        return path

    def load_week_papers(self, week_id: str) -> tuple[date, date, list[str], list[RadarPaper]]:
        """Load a week's papers from JSON snapshot (falling back to SQLite if needed)."""
        path = self.papers_path(week_id)
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            start_d = date.fromisoformat(raw["start_date"])
            end_d = date.fromisoformat(raw["end_date"])
            categories = list(raw.get("categories") or [])
            papers = [RadarPaper.model_validate(item) for item in raw.get("papers") or []]
            return start_d, end_d, categories, papers

        with self._connect() as conn:
            run = conn.execute("SELECT * FROM weekly_runs WHERE week_id = ?", (week_id,)).fetchone()
            if run is None:
                raise RadarError(f"No harvested data found for week '{week_id}'. Run `paper-wiki radar harvest` first.")
            rows = conn.execute("SELECT payload_json FROM week_papers WHERE week_id = ?", (week_id,)).fetchall()
        papers = [RadarPaper.model_validate_json(row["payload_json"]) for row in rows]
        return (
            date.fromisoformat(run["start_date"]),
            date.fromisoformat(run["end_date"]),
            json.loads(run["categories_json"]),
            papers,
        )

    def load_historical_papers(self, week_ids: list[str]) -> dict[str, list[RadarPaper]]:
        """Load papers for multiple historical week IDs from SQLite."""
        if not week_ids:
            return {}
        placeholders = ",".join("?" for _ in week_ids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT week_id, payload_json FROM week_papers WHERE week_id IN ({placeholders})",
                tuple(week_ids),
            ).fetchall()
        grouped: dict[str, list[RadarPaper]] = {}
        for row in rows:
            grouped.setdefault(row["week_id"], []).append(RadarPaper.model_validate_json(row["payload_json"]))
        return grouped

    def save_analysis(self, analysis: WeeklyRadarAnalysis) -> Path:
        path = self.analysis_path(analysis.week_id)
        self._write_json_atomic(path, analysis.model_dump(mode="json"))
        return path

    def load_analysis(self, week_id: str) -> WeeklyRadarAnalysis:
        path = self.analysis_path(week_id)
        if not path.is_file():
            raise RadarError(f"No analysis found for week '{week_id}'. Run `paper-wiki radar analyze` first.")
        return WeeklyRadarAnalysis.model_validate_json(path.read_text(encoding="utf-8"))

    def save_report(self, week_id: str, markdown_text: str) -> Path:
        path = self.report_path(week_id)
        tmp = path.with_suffix(".md.tmp")
        tmp.write_text(markdown_text, encoding="utf-8")
        tmp.replace(path)
        return path

    def list_weeks(self) -> list[RadarWeekSummary]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM weekly_runs ORDER BY week_id DESC").fetchall()
        summaries: list[RadarWeekSummary] = []
        for row in rows:
            wid = str(row["week_id"])
            summaries.append(
                RadarWeekSummary(
                    week_id=wid,
                    start_date=date.fromisoformat(row["start_date"]),
                    end_date=date.fromisoformat(row["end_date"]),
                    categories=json.loads(row["categories_json"]),
                    total_papers=int(row["total_papers"]),
                    industry_hit_count=int(row["industry_hit_count"]),
                    academic_hit_count=int(row["academic_hit_count"]),
                    hf_hit_count=int(row["hf_hit_count"]),
                    has_analysis=(self.weeks_dir / wid / "analysis.json").is_file(),
                    has_report=(self.weeks_dir / wid / "weekly_report.md").is_file(),
                    updated_at=str(row["updated_at"]),
                )
            )
        return summaries

    @staticmethod
    def _write_json_atomic(path: Path, data: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
