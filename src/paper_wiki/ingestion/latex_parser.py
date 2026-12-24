from __future__ import annotations

import logging
import re
from pathlib import Path

from paper_wiki.core.models import ParsedPaper

logger = logging.getLogger(__name__)


TARGET_SECTIONS: dict[str, list[str]] = {
    "introduction": ["introduction", "motivation", "overview"],
    "related_work": ["related work", "background", "prior work", "literature review", "related"],
    "method": [
        "method",
        "approach",
        "model",
        "framework",
        "proposed",
        "our method",
        "methodology",
        "technique",
        "algorithm",
    ],
    "experiments": ["experiment", "evaluation", "result", "empirical", "analysis", "benchmark"],
}

# 给 LLM 的正文顺序：先给摘要和主张相关章节，再给实验与相关工作。
# 这样在截断时能优先保留最影响语义产物质量的信息。
ASSEMBLY_ORDER = ["abstract", "introduction", "method", "related_work", "experiments"]

_AFFILIATION_COMMANDS = ("affiliations", "affiliation", "affil", "institute", "institution", "address")
_INSTITUTION_RE = re.compile(
    r"universit|institut|college|school|academy|laborator|\blabs?\b|research|department|\bdept\b|"
    r"cent(?:er|re)\b|\binc\b|\bltd\b|corporation|\bcorp\b|company|\b(?:google|microsoft|meta|deepmind|openai|"
    r"anthropic|alibaba|tencent|baidu|bytedance|huawei|nvidia|amazon|apple|ibm|salesforce|xiaomi|meituan|"
    r"kuaishou|jd|ant group|sensetime|shanghai ai)\b|大学|学院|研究院|研究所|实验室|公司|中心",
    re.IGNORECASE,
)


_GENERIC_EMAIL_DOMAINS = {
    "gmail",
    "googlemail",
    "outlook",
    "hotmail",
    "live",
    "yahoo",
    "icloud",
    "me",
    "qq",
    "163",
    "126",
    "sina",
    "foxmail",
    "proton",
    "protonmail",
    "edu",
    "ac",
    "org",
    "com",
    "net",
}

_RESERVED_LATEX_MACROS = frozenset({
    "maketitle",
    "title",
    "author",
    "date",
    "abstract",
    "section",
    "subsection",
    "subsubsection",
    "paragraph",
    "subparagraph",
    "chapter",
    "part",
    "textbf",
    "textit",
    "texttt",
    "textsc",
    "textsf",
    "textrm",
    "emph",
    "underline",
    "color",
    "textcolor",
    "colorbox",
    "url",
    "href",
    "cite",
    "citep",
    "citet",
    "citealp",
    "citealt",
    "ref",
    "eqref",
    "autoref",
    "cref",
    "Cref",
    "label",
    "footnote",
    "footnotetext",
    "thanks",
    "caption",
    "includegraphics",
    "item",
    "and",
    "And",
    "AND",
    "quad",
    "qquad",
    "hfill",
    "newline",
    "xspace",
    "arraystretch",
    "baselinestretch",
    "topfraction",
    "bottomfraction",
    "dbltopfraction",
    "textfraction",
    "floatpagefraction",
    "dblfloatpagefraction",
    "headrule",
    "footrule",
    "today",
    "figurename",
    "tablename",
    "refname",
    "bibname",
    "contentsname",
    "appendixname",
    "proofname",
    "UrlFont",
    "rmdefault",
    "sfdefault",
    "ttdefault",
    "familydefault",
    "encodingdefault",
    "seriesdefault",
    "shapedefault",
    "labelitemi",
    "labelitemii",
    "labelitemiii",
    "labelenumi",
    "labelenumii",
    "itemsep",
    "parskip",
    "parindent",
    "textwidth",
    "linewidth",
    "columnsep",
    "baselineskip",
    "tabcolsep",
    "fboxsep",
    "fboxrule",
})

_UNSAFE_MACRO_BODY_RE = re.compile(
    r"\\(?:begin|end|def|gdef|edef|xdef|let|newcommand|renewcommand|providecommand|DeclareRobustCommand|"
    r"setlength|addtolength|fontsize|selectfont|fontfamily|fontencoding|fontseries|fontshape|"
    r"raggedright|raggedleft|centering|vbox|hbox|hrule|rule|par|begingroup|endgroup|"
    r"if[a-zA-Z]*|csname|endcsname|usebox|savebox|sbox|includegraphics|Needspace|"
    r"pagestyle|thispagestyle|footnotetext|footnote|thanks|label|ref|cite[a-z]*|"
    r"makeatletter|makeatother|catcode|penalty|vskip|hskip|vspace|hspace|setlist|"
    r"definecolor|hypersetup|newtcolorbox|maketitle|section|subsection|paragraph|item)\b"
)

_MACRO_DEF_START_RE = re.compile(
    r"\\(?P<kind>(?:re|provide)?newcommand|DeclareRobustCommand|[gex]?def)(?P<star>\*?)\s*"
    r"(?:\{\s*\\(?P<braced_name>[A-Za-z]+)\s*\}|\\(?P<bare_name>[A-Za-z]+))"
)

_STYLE_SWITCH_RE = re.compile(
    r"\\(?:bfseries|mdseries|itshape|upshape|scshape|slshape|rmfamily|sffamily|ttfamily|"
    r"normalfont|selectfont|protect|relax|noindent|centering|raggedright|raggedleft|"
    r"tiny|scriptsize|footnotesize|small|normalsize|large|Large|LARGE|huge|Huge|"
    r"bf|it|rm|sf|tt|sc|par|medskip|smallskip|bigskip)\b"
)

_TEX_GLUE_ASSIGN_RE = re.compile(
    r"\\(?:spaceskip|xspaceskip|baselineskip|lineskip|parindent|parskip|leftskip|rightskip|tabskip)"
    r"\s*=\s*[-+]?\d*\.?\d+\s*(?:pt|em|ex|cm|mm|in|pc|bp|dd|cc|sp|mu)\b"
    r"(?:\s*(?:plus|minus)\s*[-+]?\d*\.?\d+\s*(?:pt|em|ex|cm|mm|in|pc|bp|dd|cc|sp|mu)\b)*"
)

_DROP_2ARG_CMD_RE = re.compile(
    r"\\(?:fontsize|setlength|addtolength|rule|definecolor|setcounter|addtocounter|colorlet)\*?(?![A-Za-z])"
)
_DROP_1ARG_CMD_RE = re.compile(
    r"\\(?:includegraphics|hspace|vspace|hskip|vskip|phantom|hphantom|vphantom|usebox|"
    r"thanks|footnote|footnotetext|label|color|pagecolor|fontfamily|fontencoding|"
    r"fontseries|fontshape|hypersetup)\*?(?![A-Za-z])"
)
_UNWRAP_3ARG_CMD_RE = re.compile(r"\\resizebox\*?(?![A-Za-z])")
_UNWRAP_2ARG_CMD_RE = re.compile(
    r"\\(?:textcolor|colorbox|raisebox|scalebox|href|hyperlink|hypertarget|texorpdfstring)\*?(?![A-Za-z])"
)
_IF_FILE_EXISTS_RE = re.compile(r"\\IfFileExists\b")


def _looks_like_person(name: str) -> bool:
    """排除 MBZUAI、PolyU、MIT CSAIL 这类混在作者行里的机构缩写。"""
    if len(name) < 2 or name.isupper():
        return False
    return " " in name or "-" in name or any(ord(char) > 0x2E80 for char in name)


class LaTeXParser:
    """将 raw/{slug}/ 中的 LaTeX 源码整理成适合 LLM 消费的论文文本。"""

    def __init__(self, max_chars: int = 4000) -> None:
        self.max_chars = max_chars
        self._source_files: list[str] = []

    def parse(self, paper_dir: Path) -> ParsedPaper:
        """
        解析单篇论文目录，返回正文、元数据、命中章节和实际读取的源文件。
        """
        paper_dir = paper_dir.resolve()
        logger.info("开始解析 LaTeX 目录：%s", paper_dir)
        if not paper_dir.exists() or not paper_dir.is_dir():
            logger.error("论文目录不存在或不是目录：%s", paper_dir)
            raise FileNotFoundError(f"Paper directory does not exist: {paper_dir}")

        # 重置 source_files
        self._source_files = []

        # 1. 定位主文件
        entry = self._find_entry_file(paper_dir)
        logger.info("识别到 LaTeX 入口文件：%s", entry.relative_to(paper_dir))
        # 2. 组成一份完整 LaTeX 文本
        merged = self._inline_inputs(entry, paper_dir)
        
        # 元数据和章节切分需要保留 LaTeX 命令结构，因此这里先去注释并展开简单的无参宏（如 \method）。
        cleaned_for_meta = self._expand_simple_macros(self._strip_comments(merged))

        title = self._extract_title(cleaned_for_meta)
        authors = self._extract_authors(cleaned_for_meta)
        abstract = self._extract_abstract(cleaned_for_meta)
        sections = self._split_by_section(cleaned_for_meta)
        matched = self._match_target_sections(sections)
        raw_text = self._assemble_and_truncate(abstract, matched, self.max_chars)
        matched_flags = {key: key in matched for key in TARGET_SECTIONS}
        logger.info(
            "LaTeX 解析完成：source_files=%d, estimated_tokens=%d, matched_sections=%s",
            len(self._source_files),
            max(1, int(len(raw_text) / 3.5)),
            matched_flags,
        )
        logger.debug("实际内联文件列表：%s", self._source_files)

        return ParsedPaper(
            slug=paper_dir.name,
            raw_text=raw_text,
            estimated_tokens=max(1, int(len(raw_text) / 3.5)),
            source_files=self._source_files,
            matched_sections=matched_flags,
            title=title or paper_dir.name,
            authors=authors,
            abstract=abstract,
            entry_file=str(entry.relative_to(paper_dir)),
        )

    def extract_people(self, paper_dir: Path) -> tuple[list[str], list[str]]:
        """只读地从 raw LaTeX 中提取 (作者, 单位)，不解析正文。"""
        paper_dir = paper_dir.resolve()
        self._source_files = []
        merged = self._strip_comments(self._inline_inputs(self._find_entry_file(paper_dir), paper_dir))
        return self._extract_authors(merged), self._extract_affiliations(merged)

    def extract_code_url(self, paper_dir: Path) -> str:
        """只读地从 raw LaTeX 中尽量提取论文对应的开源代码仓库链接。"""
        paper_dir = paper_dir.resolve()
        self._source_files = []
        merged = self._strip_comments(self._inline_inputs(self._find_entry_file(paper_dir), paper_dir))
        return self._extract_code_url(merged)

    @staticmethod
    def _extract_code_url(text: str) -> str:
        """提取 GitHub / GitLab / Codeberg 等代码仓库链接，忽略参考文献和模板链接。"""
        # Cut off bibliography/references so we only look at the paper's own preamble & body.
        cut = re.search(r"\\(?:bibliography|begin\{thebibliography\})", text, flags=re.IGNORECASE)
        scope = text[: cut.start()] if cut else text
        pattern = re.compile(
            r"https?://(?:www\.)?(?:github\.com|gitlab\.com|codeberg\.org)/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",
            flags=re.IGNORECASE,
        )
        ignored_owners = {"acl-org", "overleaf", "latex3", "latex", "tex-live", "ctan"}
        matches: list[tuple[int, str]] = []
        seen: set[str] = set()
        for match in pattern.finditer(scope):
            url = match.group(0).rstrip(".,;:)}\\'\"")
            if url.endswith(".git"):
                url = url[:-4]
            parts = url.split("/")
            if len(parts) < 5:
                continue
            owner = parts[3].lower()
            if owner in ignored_owners or url in seen:
                continue
            seen.add(url)
            window = scope[max(0, match.start() - 120) : min(len(scope), match.end() + 80)].lower()
            score = 0
            if any(k in window for k in ("repourl", "codeurl", "our code", "source code", "code is available", "github", "repository", "implementation")):
                score += 2
            if match.start() < 6000:
                score += 1
            matches.append((score, url))
        if not matches:
            return ""
        matches.sort(key=lambda item: item[0], reverse=True)
        return matches[0][1]

    def _find_entry_file(self, paper_dir: Path) -> Path:
        """定位主 tex 文件；优先常见文件名，其次寻找包含 \\begin{document} 的文件。"""
        preferred = ["main.tex", "paper.tex", "article.tex"]
        for name in preferred:
            path = paper_dir / name
            if path.exists():
                logger.debug("使用常见主文件名命中入口：%s", path.name)
                return path

        # 有些论文主文件叫 colm2026_conference.tex / iclr2026_conference.tex；
        # 这类文件通常包含 \begin{document}，比“最大 tex 文件”更可靠。
        tex_files = [p for p in paper_dir.glob("*.tex") if p.is_file()]
        if not tex_files:
            tex_files = [p for p in paper_dir.rglob("*.tex") if p.is_file()]
        if not tex_files:
            raise FileNotFoundError(f"No .tex file found under {paper_dir}")
        document_files = [
            path
            for path in tex_files
            if r"\begin{document}" in path.read_text(encoding="utf-8", errors="ignore")
        ]
        if document_files:
            chosen = max(document_files, key=lambda path: path.stat().st_size)
            logger.debug("使用包含 begin{document} 的文件作为入口：%s", chosen.name)
            return chosen
        chosen = max(tex_files, key=lambda path: path.stat().st_size)
        logger.warning("未找到明确主文件，退化为使用最大 tex 文件：%s", chosen.name)
        return chosen

    def _inline_inputs(
        self,
        tex_path: Path,
        base_dir: Path,
        visited: set[Path] | None = None,
    ) -> str:
        """递归内联 \\input / \\include，组成一份完整 LaTeX 文本。"""
        visited = visited or set()
        tex_path = tex_path.resolve()
        if tex_path in visited:
            # 防止循环 include 导致无限递归。
            logger.warning("跳过循环引用的 LaTeX 文件：%s", tex_path)
            return ""
        visited.add(tex_path)
        self._source_files.append(str(tex_path.relative_to(base_dir)))

        text = tex_path.read_text(encoding="utf-8", errors="ignore")
        pattern = re.compile(r"\\(?:input|include)\s*\{([^}]+)\}")

        def replace(match: re.Match[str]) -> str:
            ref = match.group(1).strip()
            child = self._resolve_input_path(ref, tex_path.parent, base_dir)
            if child is None:
                logger.warning("无法解析 LaTeX input/include：ref=%s, current=%s", ref, tex_path)
                return f"\n% Paper-Wiki warning: unresolved input {ref}\n"
            logger.debug("内联 LaTeX 文件：%s -> %s", tex_path.relative_to(base_dir), child.relative_to(base_dir))
            return "\n" + self._inline_inputs(child, base_dir, visited) + "\n"

        return pattern.sub(replace, text)

    def _resolve_input_path(self, ref: str, current_dir: Path, base_dir: Path) -> Path | None:
        """解析 \\input{...} 路径，兼容无 .tex 后缀和相对当前文件的写法。"""
        candidates: list[Path] = []
        raw = Path(ref)
        for root in [current_dir, base_dir]:
            candidate = root / raw
            candidates.append(candidate)
            # 不能用 with_suffix(".tex")：1.introduction 会被误改成 1.tex。
            if not str(candidate).endswith(".tex"):
                candidates.append(Path(str(candidate) + ".tex"))
        for candidate in candidates:
            if candidate.exists() and candidate.is_file():
                return candidate.resolve()
        return None

    def _split_by_section(self, text: str) -> dict[str, str]:
        """
        按 section/subsection 切分论文文本Chunk，保留标题到下一标题之间的内容。
        """
        heading = re.compile(
            r"\\(?P<level>section|subsection)\*?(?:\[[^\]]*\])?\{(?P<title>[^{}]+)\}",
            flags=re.IGNORECASE,
        )
        matches = list(heading.finditer(text))
        sections: dict[str, str] = {}
        for index, match in enumerate(matches):
            start = match.end()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            key = self._clean_inline_latex(match.group("title")).strip()
            if not key:
                continue
            level = match.group("level").lower()
            # subsection 也参与匹配，用于 Related Work 写在 Introduction 子节里的情况。
            section_key = key if level == "section" else f"{key} [subsection]"
            sections[section_key] = text[start:end]
        return sections

    def _match_target_sections(self, sections: dict[str, str]) -> dict[str, str]:
        """
        O(n*n): 通过切分好的Chunk的Title来判断（关键词匹配），当前Chunk属于哪个目标列别，并返回目标列别和Chunk内容。

        1. 命中 \\section 时，会合并其后连续的 \\subsection，除非子节标题明确属于另一个目标类别（例如 Introduction 下的 Related Work）。
        """
        matched: dict[str, str] = {}
        items = list(sections.items())
        consumed: set[int] = set()
        # 遍历切分的所有的论文文本Chunk
        for index, (title, content) in enumerate(items):
            if index in consumed:
                continue

            is_subsection = "[subsection]" in title
            normalized = self._normalize_section_title(title)
            # 通过Chunk Title（normalized）来判断Chunk属于哪个目标类别
            for target, keywords in TARGET_SECTIONS.items():
                if target in matched:
                    continue
                if not any(keyword in normalized for keyword in keywords):
                    continue

                if is_subsection:
                    block = content
                else:
                    block, consumed_indices = self._collect_section_block(items, index, target)
                    consumed.update(consumed_indices)

                matched[target] = self._strip_latex_noise(block)
                break

        return matched

    def _normalize_section_title(self, title: str) -> str:
        return title.lower().replace("_", " ").replace(" [subsection]", "").strip()

    def _match_targets_for_title(self, title: str) -> list[str]:
        normalized = self._normalize_section_title(title)
        return [
            target
            for target, keywords in TARGET_SECTIONS.items()
            if any(keyword in normalized for keyword in keywords)
        ]

    def _collect_section_block(
        self,
        items: list[tuple[str, str]],
        start_index: int,
        parent_target: str,
    ) -> tuple[str, set[int]]:
        """
        合并 section 与其后 subsection。

        默认把子节并入父 section；若子节标题命中且仅命中另一个目标类别，
        则停止合并，留给后续独立匹配（如 Introduction 下的 Related Work）。
        """
        parts = [items[start_index][1]]
        consumed: set[int] = set()

        for index in range(start_index + 1, len(items)):
            child_title, child_content = items[index]
            if "[subsection]" not in child_title:
                break

            child_targets = self._match_targets_for_title(child_title)
            if child_targets and parent_target not in child_targets:
                break

            parts.append(child_content)
            consumed.add(index)

        return "\n\n".join(parts), consumed

    def _extract_abstract(self, text: str) -> str:
        """
        抽取 abstract 环境；没有摘要时返回空字符串，后续 prompt 会降级处理。
        """
        match = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", text, flags=re.DOTALL | re.IGNORECASE)
        if not match:
            return ""
        return self._strip_latex_noise(match.group(1))

    def _strip_latex_noise(self, text: str) -> str:
        """
        清理对 LLM 无帮助的排版命令，同时尽量保留正文、引用线索和 caption。
        """
        text = self._strip_comments(text)
        text = self._replace_float_env_with_captions(text)
        # 在清洗前把 [FIGURE: ...] 标记藏起来，防止路径中的 _ 被 _clean_inline_latex 替换成空格。
        figure_markers: dict[str, str] = {}

        def _hide_figure(m: re.Match) -> str:  # type: ignore[type-arg]
            key = f"XFIGUREX{len(figure_markers)}XFIGUREX"
            figure_markers[key] = m.group(0)
            return key

        text = re.sub(r"\[FIGURE:[^\]]*\]", _hide_figure, text)
        text = re.sub(r"\\(?:vspace|hspace|setlength|addtolength)\*?(?:\[[^\]]*\])?\{[^{}]*\}", " ", text)
        text = re.sub(r"\\label\{[^{}]*\}", " ", text)
        text = re.sub(r"\\ref\{([^{}]*)\}", r"\1", text)
        text = re.sub(r"\\cite[tpa]?\*?(?:\[[^\]]*\]){0,2}\{([^{}]*)\}", r"[\1]", text)
        text = re.sub(r"\\url\{([^{}]*)\}", r"\1", text)
        text = self._clean_inline_latex(text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        # 还原 [FIGURE: ...] 标记，路径保持原始形式。
        for key, marker in figure_markers.items():
            text = text.replace(key, marker)
        return text.strip()

    def _replace_float_env_with_captions(self, text: str) -> str:
        """删除大段图表/算法环境，但保留 caption；figure 环境额外保留图片路径供 LLM 引用。"""
        figure_envs = {"figure", "figure*", "wrapfigure"}
        other_envs = ["algorithm", "algorithm*", "lstlisting", "table", "table*"]

        for env in list(figure_envs) + other_envs:
            escaped = re.escape(env)
            pattern = re.compile(rf"\\begin\{{{escaped}\}}(.*?)\\end\{{{escaped}\}}", re.DOTALL | re.IGNORECASE)

            def repl(match: re.Match[str], _env: str = env) -> str:
                body = match.group(1)
                captions = re.findall(r"\\caption(?:\[[^\]]*\])?\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", body)
                caption_lines = [f"Caption: {self._clean_inline_latex(c)}" for c in captions]

                if _env in figure_envs:
                    graphic = re.search(r"\\includegraphics(?:\[[^\]]*\])?\{([^{}]+)\}", body)
                    label = re.search(r"\\label\{([^{}]+)\}", body)
                    if graphic:
                        path = graphic.group(1)
                        lbl = label.group(1) if label else ""
                        figure_line = f"[FIGURE: {path} | {lbl}]" if lbl else f"[FIGURE: {path}]"
                        return "\n".join([figure_line] + caption_lines)

                return "\n".join(caption_lines)

            text = pattern.sub(repl, text)
        return text

    def _assemble_and_truncate(self, abstract: str, sections: dict[str, str], max_chars: int | None = None) -> str:
        """
        按固定优先级拼接正文；
        超长时保留摘要、引言和方法，裁剪次要部分。
        """
        parts: list[tuple[str, str]] = []
        if abstract:
            parts.append(("Abstract", abstract))
        for key in ASSEMBLY_ORDER[1:]:
            if content := sections.get(key):
                parts.append((key.replace("_", " ").title(), content))

        assembled = "\n\n".join(f"## {title}\n\n{content.strip()}" for title, content in parts if content.strip())
        limit = max_chars or self.max_chars
        if len(assembled) <= limit:
            return assembled

        # 超长论文优先保留“这篇论文要解决什么”和“怎么解决”。
        logger.warning("解析文本超过限制，将按优先级裁剪：chars=%d, limit=%d", len(assembled), limit)
        priority = [("Abstract", abstract), ("Introduction", sections.get("introduction", "")), ("Method", sections.get("method", ""))]
        essential = "\n\n".join(f"## {title}\n\n{content.strip()}" for title, content in priority if content.strip())
        if len(essential) >= limit:
            return essential[:limit].rsplit(" ", 1)[0].strip() + "\n\n[TRUNCATED]"

        remaining = limit - len(essential) - len("\n\n[TRUNCATED]")
        tail = "\n\n".join(
            f"## {title}\n\n{content.strip()}"
            for title, content in [
                ("Related Work", sections.get("related_work", "")),
                ("Experiments", sections.get("experiments", "")),
            ]
            if content.strip()
        )
        return (essential + "\n\n" + tail[:remaining].rsplit(" ", 1)[0].strip() + "\n\n[TRUNCATED]").strip()

    def _extract_title(self, text: str) -> str:
        """提取论文标题，兼容 \\title / \\icmltitle / \\icmltitlerunning 及 hypersetup pdftitle 兜底。"""
        candidate = ""
        for command in ("title", "icmltitle", "icmltitlerunning"):
            raw = self._extract_command_raw(text, command)
            if not raw:
                continue
            cleaned = self._clean_inline_latex(raw)
            if cleaned:
                candidate = cleaned
                break
        if not candidate or candidate.startswith(":"):
            pdftitle = self._extract_hypersetup_pdftitle(text)
            if pdftitle and (not candidate or len(pdftitle) > len(candidate)):
                return pdftitle
        return candidate

    def _extract_hypersetup_pdftitle(self, text: str) -> str:
        for args in self._iter_command_args(text, "hypersetup"):
            body = args[0]
            match = re.search(r"\bpdftitle\s*=\s*", body)
            if not match:
                continue
            pos = match.end()
            if pos < len(body) and body[pos] == "{":
                closing = self._matching_brace(body, pos)
                if closing is not None:
                    raw = body[pos + 1 : closing]
                    cleaned = self._clean_inline_latex(raw)
                    if cleaned:
                        return cleaned
        return ""

    def _extract_command(self, text: str, command: str) -> str:
        """提取 \\title / \\author 这类命令，手动计数花括号以兼容嵌套命令。"""
        raw = self._extract_command_raw(text, command)
        return self._clean_inline_latex(raw) if raw else ""

    def _extract_command_raw(self, text: str, command: str) -> str:
        args = next(self._iter_command_args(text, command), None)
        return args[0] if args else ""

    def _iter_command_args(self, text: str, command: str, n_args: int = 1):
        """依次产出每处 \\command{...}{...} 的前 n_args 个花括号参数（未清洗）。"""
        for match in re.finditer(rf"\\{command}\*?\s*(?:\[[^\]]*\])?\s*\{{", text):
            args: list[str] = []
            position = match.end() - 1
            while len(args) < n_args:
                closing = self._matching_brace(text, position)
                if closing is None:
                    break
                args.append(text[position + 1 : closing])
                position = closing + 1
                while position < len(text) and text[position].isspace():
                    position += 1
                if position >= len(text) or text[position] != "{":
                    break
            if len(args) == n_args:
                yield args

    @staticmethod
    def _matching_brace(text: str, start: int) -> int | None:
        depth = 0
        for index in range(start, len(text)):
            char = text[index]
            if char == "{" and (index == 0 or text[index - 1] != "\\"):
                depth += 1
            elif char == "}" and (index == 0 or text[index - 1] != "\\"):
                depth -= 1
                if depth == 0:
                    return index
        return None

    def _has_separate_affiliations(self, text: str) -> bool:
        return any(re.search(rf"\\{command}\*?\s*(?:\[[^\]]*\])?\s*\{{", text) for command in _AFFILIATION_COMMANDS) or (
            "\\icmlaffiliation" in text
        )

    def _author_lines(self, raw: str, *, keep_markers: bool = False) -> list[list[str]]:
        """把 \\author 块按 \\And 分组，每组按 \\\\ / 换行 / 表格列切成清洗后的行。"""
        raw = re.sub(r"\$[^$]*\$", " ", raw)
        raw = re.sub(
            r"\\(?:thanks|footnote|footnotetext|email|texttt|url|href|corref|fnref|tnoteref|orcidlink|"
            r"hspace|vspace|hskip|vskip|includegraphics|IEEEauthorrefmark|inst)\*?\s*(?:\[[^\]]*\])?\s*"
            r"\{(?:[^{}]|\{[^{}]*\})*\}",
            " ",
            raw,
        )
        if not keep_markers:
            raw = re.sub(r"\\textsuperscript\s*\{(?:[^{}]|\{[^{}]*\})*\}", " ", raw)
        raw = re.sub(r"\\(?:begin|end)\{(?:tabular|center|minipage)\*?\}(?:\{[^{}]*\}|\[[^\]]*\])*", "\n", raw)
        raw = re.sub(r"\\['`^\"~=.]\{?([A-Za-z])\}?", r"\1", raw)
        # \quad / \qquad / \hfill commonly separate authors or institutions on the same line.
        raw = re.sub(r"\\(?:quad|qquad|hfill)\b", " ; ", raw)
        raw = re.sub(r"\\(?:newline|par)\b", "\n", raw)
        raw = re.sub(r"\\footnotemark\b(?:\[[^\]]*\])?", " ", raw).replace("~", " ")
        raw = raw.replace("\\&", "\x00")
        groups = re.split(r"\\(?:AND|And|and)\b", raw)
        result: list[list[str]] = []
        for group in groups:
            lines = []
            for line in re.split(r"\\\\(?:\[[^\]]*\])?|\n|&", group):
                cleaned = self._clean_inline_latex(line).replace("\x00", "&")
                cleaned = re.sub(r"^(?:organization|addressline|institution)\s*=\s*", "", cleaned)
                cleaned = re.sub(r"\[[^\]]*\]|[*†‡§¶]+|\\", " ", cleaned)
                cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;")
                if cleaned:
                    lines.append(cleaned)
            if lines:
                result.append(lines)
        return result

    @staticmethod
    def _extract_email_domains(raw_blocks: list[str]) -> set[str]:
        domains: set[str] = set()
        for block in raw_blocks:
            for match in re.finditer(r"@([A-Za-z0-9-]+)\.[A-Za-z]{2,}", block):
                domain = match.group(1).lower()
                if len(domain) >= 4 and domain not in _GENERIC_EMAIL_DOMAINS:
                    domains.add(domain)
        return domains

    @staticmethod
    def _looks_like_affiliation(line: str) -> bool:
        return "@" in line or bool(_INSTITUTION_RE.search(line)) or bool(re.match(r"^\d+\s*\D", line))

    def _extract_authors(self, text: str) -> list[str]:
        """
        从 author 命令中提取作者名，去掉邮箱、单位和简单上标编号。

        论文另有 \\affiliations / \\affiliation / \\institute 等命令时，\\author 内所有行都视为作者；
        否则（NeurIPS/ACL 风格）每个 \\And 分组只取第一行作者名，其余行是单位。
        """
        icml = [self._clean_inline_latex(args[0]) for args in self._iter_command_args(text, "icmlauthor", 2)]
        if icml:
            return [name for name in icml if name]
        blocks = [args[0] for args in self._iter_command_args(text, "author")]
        if not blocks:
            return []
        separate = self._has_separate_affiliations(text)
        authors: list[str] = []
        for block in blocks:
            for lines in self._author_lines(block):
                for line in lines:
                    if self._looks_like_affiliation(line):
                        if separate:
                            continue
                        break
                    for chunk in re.split(r",|;| and ", line):
                        name = re.sub(r"\b\d+\b|(?<=[A-Za-z])\d+$", "", chunk.strip()).strip(" ,;")
                        if _looks_like_person(name) and name not in authors:
                            authors.append(name)
        return authors

    def _extract_affiliations(self, text: str) -> list[str]:
        """尽力提取作者单位；保留机构名以及与作者邮箱域名匹配的组织名。"""
        blocks: list[str] = []
        for command in _AFFILIATION_COMMANDS:
            blocks.extend(args[0] for args in self._iter_command_args(text, command))
        blocks.extend(args[1] for args in self._iter_command_args(text, "icmlaffiliation", 2))
        author_blocks = [args[0] for args in self._iter_command_args(text, "author")]
        email_domains = self._extract_email_domains(blocks + author_blocks)
        if not blocks:
            lines = [
                line
                for raw_block in author_blocks
                for group in self._author_lines(raw_block)
                for line in group[1:]
            ]
        else:
            lines = [line for block in blocks for group in self._author_lines(block) for line in group]
        affiliations: list[str] = []
        for line in lines:
            for part in re.split(r";|,\s*\d+(?=[A-Z])", line):
                name = re.sub(r"^\d+\s*", "", part).strip(" ,;")
                if not name or "@" in name:
                    continue
                compact = re.sub(r"[^a-z0-9]", "", name.lower())
                matches_domain = any(domain in compact for domain in email_domains)
                if not _INSTITUTION_RE.search(name) and not matches_domain:
                    continue
                if name not in affiliations:
                    affiliations.append(name)
        return affiliations[:6]

    def _strip_comments(self, text: str) -> str:
        """去除 LaTeX 注释；保留转义百分号 \\%。"""
        lines = []
        for line in text.splitlines():
            stripped = line.lstrip()
            if stripped.startswith("%"):
                continue
            lines.append(re.sub(r"(?<!\\)%.*$", "", line))
        return "\n".join(lines)

    def _expand_simple_macros(self, text: str) -> str:
        """展开导言区定义的简单无参文本宏（如 \\newcommand{\\method}{\\textsc{RRSI}\\xspace}）。"""
        macros, def_spans = self._extract_simple_macros(text)
        if not macros:
            return text

        # Protect macro definition statements and verbatim-like environments from self-expansion.
        protected_spans = list(def_spans)
        for env in ("verbatim", "lstlisting", "minted"):
            for match in re.finditer(
                rf"\\begin\{{{env}\}}.*?\\end\{{{env}\}}",
                text,
                flags=re.DOTALL | re.IGNORECASE,
            ):
                protected_spans.append((match.start(), match.end()))

        protected_spans.sort()
        merged_spans: list[tuple[int, int]] = []
        for start, end in protected_spans:
            if merged_spans and start <= merged_spans[-1][1]:
                merged_spans[-1] = (merged_spans[-1][0], max(merged_spans[-1][1], end))
            else:
                merged_spans.append((start, end))

        pattern = re.compile(
            r"(?<!\\)\\("
            + "|".join(re.escape(name) for name in sorted(macros, key=len, reverse=True))
            + r")(?![A-Za-z@])(?:\{\})?"
        )

        def _expand_segment(segment: str) -> str:
            def _repl(match: re.Match[str]) -> str:
                body = macros[match.group(1)]
                if re.search(r"\\xspace\s*$", body):
                    trimmed = re.sub(r"\\xspace\s*$", "", body)
                    next_char = segment[match.end()] if match.end() < len(segment) else ""
                    if next_char and (next_char.isalnum() or next_char in "(["):
                        return trimmed + " "
                    return trimmed
                return body

            return pattern.sub(_repl, segment)

        out: list[str] = []
        cursor = 0
        for start, end in merged_spans:
            if cursor < start:
                out.append(_expand_segment(text[cursor:start]))
            out.append(text[start:end])
            cursor = end
        if cursor < len(text):
            out.append(_expand_segment(text[cursor:]))
        return "".join(out)

    def _extract_simple_macros(self, text: str) -> tuple[dict[str, str], list[tuple[int, int]]]:
        """从导言区提取安全的 0 参数文本宏定义，并返回需保护的定义区间。"""
        doc_match = re.search(r"\\begin\{document\}", text)
        scope = text[: doc_match.start()] if doc_match else text
        macros: dict[str, str] = {}
        def_spans: list[tuple[int, int]] = []

        pos = 0
        while True:
            match = _MACRO_DEF_START_RE.search(scope, pos)
            if match is None:
                break
            kind = match.group("kind")
            name = match.group("braced_name") or match.group("bare_name") or ""
            cursor = match.end()
            while cursor < len(scope) and scope[cursor].isspace():
                cursor += 1

            is_zero_arg = True
            if kind.endswith("newcommand") or kind == "DeclareRobustCommand":
                if cursor < len(scope) and scope[cursor] == "[":
                    bracket_end = scope.find("]", cursor)
                    if bracket_end == -1:
                        pos = match.end()
                        continue
                    nargs_raw = scope[cursor + 1 : bracket_end].strip()
                    if nargs_raw != "0":
                        is_zero_arg = False
                    cursor = bracket_end + 1
                    while cursor < len(scope) and scope[cursor].isspace():
                        cursor += 1
                    if cursor < len(scope) and scope[cursor] == "[":
                        # Default optional arg -> parameterized macro.
                        is_zero_arg = False
                        opt_end = scope.find("]", cursor)
                        if opt_end != -1:
                            cursor = opt_end + 1
                            while cursor < len(scope) and scope[cursor].isspace():
                                cursor += 1

            if cursor >= len(scope) or scope[cursor] != "{":
                pos = match.end()
                continue
            closing = self._matching_brace(scope, cursor)
            if closing is None:
                pos = match.end()
                continue

            body = scope[cursor + 1 : closing].strip()
            def_spans.append((match.start(), closing + 1))
            pos = closing + 1

            if not is_zero_arg or not self._is_safe_text_macro(name, body):
                continue
            macros[name] = body

        # Resolve chained macro references (e.g. \ours -> \method) with cycle guard.
        if macros:
            chain_re = re.compile(
                r"(?<!\\)\\("
                + "|".join(re.escape(name) for name in sorted(macros, key=len, reverse=True))
                + r")(?![A-Za-z@])(?:\{\})?"
            )
            for _ in range(4):
                changed = False
                for key, value in list(macros.items()):
                    updated = chain_re.sub(
                        lambda m, _key=key: macros[m.group(1)] if m.group(1) != _key else m.group(0),
                        value,
                    )
                    if updated != value and len(updated) <= 240:
                        macros[key] = updated
                        changed = True
                if not changed:
                    break

        return macros, def_spans

    @staticmethod
    def _is_safe_text_macro(name: str, body: str) -> bool:
        if len(name) < 2 or name in _RESERVED_LATEX_MACROS or name.startswith("the"):
            return False
        if not body or len(body) > 240:
            return False
        if "#" in body or "@" in body:
            return False
        if _UNSAFE_MACRO_BODY_RE.search(body):
            return False
        if re.search(rf"(?<!\\)\\{re.escape(name)}(?![A-Za-z])", body):
            return False
        return True

    def _transform_brace_commands(
        self,
        text: str,
        cmd_re: re.Pattern[str],
        *,
        n_args: int,
        transform,
    ) -> str:
        """按花括号配对解析并替换带参数的 LaTeX 命令（兼容任意嵌套与可选 [...] 参数）。"""
        out: list[str] = []
        cursor = 0
        length = len(text)
        while cursor < length:
            match = cmd_re.search(text, cursor)
            if match is None:
                out.append(text[cursor:])
                break
            pos = match.end()
            args: list[str] = []
            while len(args) < n_args:
                while pos < length and text[pos].isspace():
                    pos += 1
                while pos < length and text[pos] == "[":
                    bracket_end = self._matching_bracket(text, pos)
                    if bracket_end is None:
                        break
                    pos = bracket_end + 1
                    while pos < length and text[pos].isspace():
                        pos += 1
                if pos >= length or text[pos] != "{":
                    break
                closing = self._matching_brace(text, pos)
                if closing is None:
                    break
                args.append(text[pos + 1 : closing])
                pos = closing + 1

            if len(args) != n_args:
                out.append(text[cursor : match.end()])
                cursor = match.end()
                continue

            out.append(text[cursor : match.start()])
            replacement = transform(args)
            if match.start() > 0 and re.search(r"\\[A-Za-z]+$", text[cursor : match.start()]):
                replacement = " " + replacement
            out.append(replacement)
            cursor = pos
        return "".join(out)

    @staticmethod
    def _matching_bracket(text: str, start: int) -> int | None:
        depth = 0
        for index in range(start, len(text)):
            char = text[index]
            if char == "[" and (index == 0 or text[index - 1] != "\\"):
                depth += 1
            elif char == "]" and (index == 0 or text[index - 1] != "\\"):
                depth -= 1
                if depth == 0:
                    return index
        return None

    def _clean_inline_latex(self, text: str) -> str:
        """把 inline LaTeX 命令退化为纯文本，清理换行/Logo/字体/颜色等排版指令。"""
        if not text:
            return ""
        # 1. Line breaks (\\, \\*, \\[-0.12em]) and explicit spaces BEFORE stripping \commands.
        text = re.sub(r"\\\\\*?(?:\[[^\]]*\])?", " ", text)
        text = text.replace("\\ ", " ").replace("~", " ")
        text = re.sub(r"\\xspace(?=[.,:;!?)\]'\"} /-]|$)", "", text)
        text = re.sub(r"\\xspace\b", " ", text)
        text = re.sub(r"\\LaTeX\b(?:\{\})?", "LaTeX", text)
        text = re.sub(r"\\TeX\b(?:\{\})?", "TeX", text)

        # Preserve escaped literal symbols.
        escaped_tokens = {
            r"\&": "\x01AMP\x01",
            r"\%": "\x01PCT\x01",
            r"\_": "\x01UND\x01",
            r"\#": "\x01HASH\x01",
            r"\$": "\x01DOL\x01",
        }
        for raw_seq, token in escaped_tokens.items():
            text = text.replace(raw_seq, token)
        text = re.sub(r"\\(?:,|;|!|:)", "", text)
        text = re.sub(r"\\(?:quad|qquad|hfill|enspace|enskip)\b", " ", text)

        # 2. Strip TeX glue/dimen register assignments and 0-arg font/layout switches.
        text = _TEX_GLUE_ASSIGN_RE.sub(" ", text)
        text = _STYLE_SWITCH_RE.sub(" ", text)

        # 3. Iteratively drop layout commands and unwrap multi-arg/1-arg text wrappers.
        for _ in range(8):
            prev = text
            text = self._transform_brace_commands(
                text,
                _IF_FILE_EXISTS_RE,
                n_args=3,
                transform=lambda a: a[1] if self._clean_inline_latex(a[1]) else a[2],
            )
            text = self._transform_brace_commands(text, _DROP_2ARG_CMD_RE, n_args=2, transform=lambda _: "")
            text = self._transform_brace_commands(text, _DROP_1ARG_CMD_RE, n_args=1, transform=lambda _: "")
            text = self._transform_brace_commands(text, _UNWRAP_3ARG_CMD_RE, n_args=3, transform=lambda a: a[2])
            text = self._transform_brace_commands(text, _UNWRAP_2ARG_CMD_RE, n_args=2, transform=lambda a: a[1])
            text = re.sub(
                r"(?<!\\)\\[a-zA-Z]+\*?(?:\[[^\]]*\])?\{([^{}]*)\}",
                lambda m: m.group(1),
                text,
            )
            if text == prev:
                break

        # 4. Strip remaining standalone commands and grouping braces.
        text = re.sub(r"\\[a-zA-Z]+\*?", " ", text)
        text = text.replace("{", "").replace("}", "")
        text = re.sub(r"[$^_]", " ", text)

        for raw_seq, token in escaped_tokens.items():
            text = text.replace(token, raw_seq[1])

        text = re.sub(r"\s+", " ", text)
        text = re.sub(r"\s+([,:;!?])", r"\1", text)
        return text.strip()
