from pathlib import Path

from paper_wiki.ingestion.latex_parser import LaTeXParser


def test_latex_parser_inlines_inputs_and_matches_sections() -> None:
    parsed = LaTeXParser(max_chars=5000).parse(Path("tests/fixtures/sample_paper"))

    assert parsed.title == "Tiny Graph Reasoning"
    assert parsed.authors == ["Ada Lovelace", "Alan Turing"]
    assert parsed.entry_file == "main.tex"
    assert parsed.source_files == ["main.tex", "sections/method.tex"]
    assert parsed.matched_sections["introduction"] is True
    assert parsed.matched_sections["method"] is True
    assert parsed.matched_sections["experiments"] is True
    assert "random-walk trajectories" in parsed.raw_text
    assert "The two-stage training pipeline" in parsed.raw_text


def test_latex_parser_includes_subsections_under_matched_section(tmp_path: Path) -> None:
    paper_dir = tmp_path / "subsection-paper"
    paper_dir.mkdir()
    (paper_dir / "main.tex").write_text(
        r"""
\documentclass{article}
\title{Subsection Paper}
\author{Test Author}
\begin{document}
\section{Our Framework}
Framework overview paragraph.
\subsection{Component A}
Details about component A.
\subsection{Component B}
Details about component B.
\section{Experiments}
Main experiment paragraph.
\subsection{Experimental Setup}
Dataset and metrics.
\end{document}
""".strip(),
        encoding="utf-8",
    )

    parsed = LaTeXParser(max_chars=10000).parse(paper_dir)

    assert parsed.matched_sections["method"] is True
    assert parsed.matched_sections["experiments"] is True
    assert "Framework overview paragraph." in parsed.raw_text
    assert "Details about component A." in parsed.raw_text
    assert "Details about component B." in parsed.raw_text
    assert "Dataset and metrics." in parsed.raw_text


def test_latex_parser_expands_zero_arg_title_and_body_macros(tmp_path: Path) -> None:
    paper_dir = tmp_path / "macro-paper"
    paper_dir.mkdir()
    (paper_dir / "main.tex").write_text(
        r"""
\documentclass{article}
\newcommand{\method}{\textsc{RRSI}\xspace}
\newcommand{\bmem}{\textsc{B-Mem}}
\title{\method: Regularized Recursive Self-Improvement of Agent Harnesses}
\author{Ada Lovelace}
\begin{document}
\begin{abstract}
We introduce Regularized Recursive Self-Improvement (\method{}). Across benchmarks, \method{} gains 30\% efficiency over \bmem{}.
\end{abstract}
\section{Introduction}
We propose \method{} for reliable harness evolution.
\end{document}
""".strip(),
        encoding="utf-8",
    )

    parsed = LaTeXParser(max_chars=10000).parse(paper_dir)

    assert parsed.title == "RRSI: Regularized Recursive Self-Improvement of Agent Harnesses"
    assert "(RRSI)" in parsed.abstract
    assert "RRSI gains 30% efficiency over B-Mem." in parsed.abstract
    assert "We propose RRSI for reliable harness evolution." in parsed.raw_text


def test_latex_parser_cleans_styled_titles_and_linebreaks(tmp_path: Path) -> None:
    parser = LaTeXParser()

    # Logo + colored letters + \\ linebreak
    raw_toolspace = (
        r"\raisebox{-4.2pt}{\includegraphics[height=1.18em]{fig/toolspace.pdf}}"
        r"\hspace{0.14em}\textcolor[HTML]{2447D6}{T}\textcolor[HTML]{3540D7}{o}"
        r"\textcolor[HTML]{4539D7}{o}\textcolor[HTML]{5632D8}{l}"
        r"\textcolor[HTML]{662BD9}{S}\textcolor[HTML]{752EDB}{p}"
        r"\textcolor[HTML]{8339DF}{a}\textcolor[HTML]{9044E2}{c}"
        r"\textcolor[HTML]{9E4FE6}{e}: Scaling Tool-Centric Environment Synthesis\\ for Long-Horizon Agents"
    )
    assert parser._clean_inline_latex(raw_toolspace) == (
        "ToolSpace: Scaling Tool-Centric Environment Synthesis for Long-Horizon Agents"
    )

    # \\ immediately before a word must not eat the word as a LaTeX command
    assert parser._clean_inline_latex(
        r"OpenSearch-VL: An Open Recipe for Frontier\\Multimodal Search Agents"
    ) == "OpenSearch-VL: An Open Recipe for Frontier Multimodal Search Agents"

    # Font switches + \color before title word must not glue onto \bfseries
    assert parser._clean_inline_latex(
        r"{\fontsize{19}{23}\fontfamily{phv}\selectfont\bfseries\color{black}Piccolo: Co-Evolving Models \\ via RSI}"
    ) == "Piccolo: Co-Evolving Models via RSI"

    # TeX glue assignment + escaped space
    assert parser._clean_inline_latex(
        r"{\spaceskip=0.2em plus 0.05em minus 0.05em KnowledgeClaw:\ Towards Agentic Knowledge}\\ Engineering"
    ) == "KnowledgeClaw: Towards Agentic Knowledge Engineering"

    # Starred \vspace* + \IfFileExists logo fallback
    assert parser._clean_inline_latex(
        r"\vspace*{-0.5cm}\IfFileExists{logo.pdf}{\includegraphics{logo.pdf}}{\fontsize{30pt}{32pt}CoEvo-RSI}\\ Subtitle"
    ) == "CoEvo-RSI Subtitle"


def test_latex_parser_supports_icmltitle_and_pdftitle_fallback(tmp_path: Path) -> None:
    parser = LaTeXParser()

    icml_tex = r"\documentclass{article}\begin{document}\icmltitle{Graph-R1: Agentic GraphRAG}\end{document}"
    assert parser._extract_title(icml_tex) == "Graph-R1: Agentic GraphRAG"

    fallback_tex = (
        r"\hypersetup{pdftitle={MyModel: Clean Fallback Title}}"
        r"\title{\unknownmacro: Clean Fallback Title}"
    )
    assert parser._extract_title(fallback_tex) == "MyModel: Clean Fallback Title"
