"""Generate the HTML user guide served at /docs/ from the Markdown in docs/user/.

    python3 scripts/dev/gen_user_docs_html.py            # rewrite frontend/static/docs/
    python3 scripts/dev/gen_user_docs_html.py --check    # exit 1 if it is out of date (CI)

docs/user/**/*.md stays the single source: re-run after editing a page (or after
scripts/dev/gen_user_parameter_docs.py regenerated the parameter pages). Each Markdown
file becomes one HTML file at the same relative path (README.md becomes index.html),
with a sidebar listing every page. The converter covers the Markdown the user docs use:
headings, paragraphs, nested bullet and numbered lists, tables, block quotes, indented
and fenced code blocks, horizontal rules, raw HTML anchor lines, and inline code, bold,
italic and links. Links between the pages are rewritten from .md to .html; links that
leave docs/user (developer and setup guides, which are not public) become plain text.
Only the standard library is used, so the script runs anywhere.
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "user"
OUT = ROOT / "frontend" / "static" / "docs"
SITE_TITLE = "Materials Modeling Platform"

# Sidebar order; pages not listed here follow in alphabetical order.
NAV_ORDER = [
    "README.md",
    "using-the-site.md",
    "dft-theory.md",
    "parameters/README.md",
    "parameters/qe.md",
    "parameters/abinit.md",
    "parameters/cp2k.md",
    "parameters/vasp.md",
    "parameters/aims.md",
    "parameters/forcefields.md",
    "parameters/lammps.md",
]

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LIST_ITEM = re.compile(r"^( *)([-*+]|\d+[.)])\s+(.*)$")
TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
HORIZONTAL_RULE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
RAW_HTML_LINE = re.compile(r"^\s*<(a|div|span|br|hr)\b[^>]*>.*$", re.IGNORECASE)
FENCE = re.compile(r"^\s*(```|~~~)")

CODE_SPAN = re.compile(r"`([^`]+)`")
LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", re.DOTALL)
ITALIC = re.compile(r"(?<![*\w])\*(?=\S)(.+?)(?<=\S)\*(?![*\w])", re.DOTALL)


# --- inline Markdown ------------------------------------------------------------------


def slugify(text: str) -> str:
    """GitHub-style anchor of a heading: lower case, punctuation removed, spaces to
    hyphens."""
    plain = re.sub(r"<[^>]+>", "", text).lower()
    plain = re.sub(r"[^\w\s-]", "", plain)
    return re.sub(r"\s+", "-", plain.strip())


def rewrite_link(target: str, page: PurePosixPath) -> str | None:
    """HTML target of a Markdown link on ``page``; None for links that leave the user
    docs."""
    if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("#"):
        return target
    path, _, anchor = target.partition("#")
    resolved = _normalize(page.parent / path)
    if resolved is None:
        return None
    if path.endswith(".md"):
        new_path = str(html_name(PurePosixPath(path)))
    elif path.endswith("/") or path == "":
        new_path = path
    else:
        return None
    return new_path + (f"#{anchor}" if anchor else "")


def _normalize(path: PurePosixPath) -> PurePosixPath | None:
    parts: list[str] = []
    for part in path.parts:
        if part == "..":
            if not parts:
                return None
            parts.pop()
        elif part not in (".", ""):
            parts.append(part)
    return PurePosixPath(*parts) if parts else PurePosixPath(".")


def render_inline(text: str, page: PurePosixPath) -> str:
    code_spans: list[str] = []

    def keep_code(match: re.Match[str]) -> str:
        code_spans.append(f"<code>{html.escape(match.group(1), quote=False)}</code>")
        return f"\x00{len(code_spans) - 1}\x00"

    def link(match: re.Match[str]) -> str:
        label, target = match.group(1), html.unescape(match.group(2))
        href = rewrite_link(target, page)
        if href is None:
            return label
        external = re.match(r"^https?:", href) is not None
        rel = ' rel="noopener" target="_blank"' if external else ""
        return f'<a href="{html.escape(href)}"{rel}>{label}</a>'

    def restore_code(match: re.Match[str]) -> str:
        return code_spans[int(match.group(1))]

    text = CODE_SPAN.sub(keep_code, text)
    text = html.escape(text, quote=False)
    text = LINK.sub(link, text)
    text = BOLD.sub(r"<strong>\1</strong>", text)
    text = ITALIC.sub(r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", restore_code, text)


# --- block Markdown -------------------------------------------------------------------


@dataclass
class Heading:
    level: int
    text: str
    anchor: str


class BlockRenderer:
    """Renders the block structure of one page and records its headings."""

    def __init__(self, page: PurePosixPath) -> None:
        self.page = page
        self.headings: list[Heading] = []
        self._anchors: set[str] = set()

    def render(self, lines: list[str], tight: bool = False) -> str:
        output: list[str] = []
        index = 0
        while index < len(lines):
            line = lines[index]
            if not line.strip():
                index += 1
                continue
            for block in (
                self._fenced_code,
                self._indented_code,
                self._heading,
                self._horizontal_rule,
                self._raw_html,
                self._block_quote,
                self._table,
                self._list,
            ):
                result = block(lines, index)
                if result is not None:
                    rendered, index = result
                    output.append(rendered)
                    break
            else:
                rendered, index = self._paragraph(lines, index, tight)
                output.append(rendered)
        return "\n".join(output)

    # Each block method returns (html, next line index), or None if the block does not
    # start at ``index``.

    def _fenced_code(self, lines: list[str], index: int):
        opening = FENCE.match(lines[index])
        if not opening:
            return None
        fence = opening.group(1)
        end = index + 1
        while end < len(lines) and not lines[end].strip().startswith(fence):
            end += 1
        code = "\n".join(lines[index + 1 : end])
        return _code_block(code), end + 1

    def _indented_code(self, lines: list[str], index: int):
        if not lines[index].startswith("    "):
            return None
        end = index
        while end < len(lines) and (
            lines[end].startswith("    ") or not lines[end].strip()
        ):
            end += 1
        while not lines[end - 1].strip():
            end -= 1
        code = "\n".join(line[4:] for line in lines[index:end])
        return _code_block(code), end

    def _heading(self, lines: list[str], index: int):
        match = HEADING.match(lines[index])
        if not match:
            return None
        level = len(match.group(1))
        text = render_inline(match.group(2), self.page)
        anchor = self._unique_anchor(slugify(text))
        self.headings.append(Heading(level, text, anchor))
        return f'<h{level} id="{anchor}">{text}</h{level}>', index + 1

    def _horizontal_rule(self, lines: list[str], index: int):
        if not HORIZONTAL_RULE.match(lines[index]):
            return None
        return "<hr>", index + 1

    def _raw_html(self, lines: list[str], index: int):
        if not RAW_HTML_LINE.match(lines[index]):
            return None
        return lines[index].strip(), index + 1

    def _block_quote(self, lines: list[str], index: int):
        if not lines[index].lstrip().startswith(">"):
            return None
        end = index
        quoted: list[str] = []
        while end < len(lines) and lines[end].lstrip().startswith(">"):
            quoted.append(re.sub(r"^\s*>\s?", "", lines[end]))
            end += 1
        return f"<blockquote>\n{self.render(quoted)}\n</blockquote>", end

    def _table(self, lines: list[str], index: int):
        is_table = (
            lines[index].lstrip().startswith("|")
            and index + 1 < len(lines)
            and TABLE_SEPARATOR.match(lines[index + 1])
        )
        if not is_table:
            return None
        header = _table_cells(lines[index])
        end = index + 2
        rows: list[list[str]] = []
        while end < len(lines) and lines[end].lstrip().startswith("|"):
            rows.append(_table_cells(lines[end]))
            end += 1

        header_cells = "".join(
            f"<th>{render_inline(cell, self.page)}</th>" for cell in header
        )
        body_rows = [
            "<tr>"
            + "".join(f"<td>{render_inline(cell, self.page)}</td>" for cell in row)
            + "</tr>"
            for row in rows
        ]
        table = (
            '<div class="table-wrap"><table>\n'
            f"<thead><tr>{header_cells}</tr></thead>\n"
            "<tbody>\n" + "\n".join(body_rows) + "\n</tbody>\n"
            "</table></div>"
        )
        return table, end

    def _list(self, lines: list[str], index: int):
        first = LIST_ITEM.match(lines[index])
        if not first:
            return None
        indent = len(first.group(1))
        ordered = first.group(2)[0].isdigit()
        items: list[list[str]] = []
        loose = False
        end = index
        while end < len(lines):
            match = LIST_ITEM.match(lines[end])
            is_sibling = (
                match is not None
                and len(match.group(1)) == indent
                and match.group(2)[0].isdigit() == ordered
            )
            if not is_sibling:
                break
            content_indent = len(lines[end]) - len(match.group(3))
            item = [match.group(3)]
            end += 1
            while end < len(lines):
                line = lines[end]
                if not line.strip():
                    following = _next_nonblank(lines, end)
                    if following is None:
                        break
                    if _indent_of(lines[following]) >= content_indent:
                        item.append("")
                        loose = True
                        end += 1
                        continue
                    break
                line_indent = _indent_of(line)
                if line_indent >= content_indent:
                    item.append(line[content_indent:])
                elif line_indent > indent and not LIST_ITEM.match(line):
                    item.append(line.strip())  # lazy continuation
                else:
                    break
                end += 1
            items.append(item)
            # A blank line between two items makes the list loose.
            if end < len(lines) and not lines[end].strip():
                following = _next_nonblank(lines, end)
                if following is not None and _is_sibling_item(
                    lines[following], indent, ordered
                ):
                    loose = True
                    end = following
                    continue
                break

        tag = "ol" if ordered else "ul"
        start = ""
        if ordered:
            number = int(first.group(2)[:-1])
            start = f' start="{number}"' if number != 1 else ""
        rendered_items = [
            f"<li>{self.render(item, tight=not loose)}</li>" for item in items
        ]
        return f"<{tag}{start}>\n" + "\n".join(rendered_items) + f"\n</{tag}>", end

    def _paragraph(self, lines: list[str], index: int, tight: bool):
        end = index
        text: list[str] = []
        while end < len(lines) and lines[end].strip():
            starts_block = end > index and (
                HEADING.match(lines[end])
                or LIST_ITEM.match(lines[end])
                or lines[end].lstrip().startswith((">", "|"))
                or FENCE.match(lines[end])
                or RAW_HTML_LINE.match(lines[end])
            )
            if starts_block:
                break
            text.append(lines[end].strip())
            end += 1
        content = render_inline("\n".join(text), self.page)
        return (content if tight else f"<p>{content}</p>"), end

    def _unique_anchor(self, anchor: str) -> str:
        candidate, number = anchor or "section", 1
        while candidate in self._anchors:
            candidate = f"{anchor}-{number}"
            number += 1
        self._anchors.add(candidate)
        return candidate


def _code_block(code: str) -> str:
    return f"<pre><code>{html.escape(code, quote=False)}</code></pre>"


def _table_cells(line: str) -> list[str]:
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        row = row[:-1]
    return [cell.strip() for cell in row.split("|")]


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _next_nonblank(lines: list[str], index: int) -> int | None:
    for following in range(index, len(lines)):
        if lines[following].strip():
            return following
    return None


def _is_sibling_item(line: str, indent: int, ordered: bool) -> bool:
    match = LIST_ITEM.match(line)
    return (
        match is not None
        and len(match.group(1)) == indent
        and match.group(2)[0].isdigit() == ordered
    )


# --- pages ----------------------------------------------------------------------------


@dataclass
class Page:
    source: PurePosixPath  # relative to docs/user, e.g. parameters/qe.md
    title: str
    body: str
    headings: list[Heading]

    @property
    def output(self) -> PurePosixPath:
        return html_name(self.source)


def html_name(path: PurePosixPath) -> PurePosixPath:
    """README.md -> index.html, anything.md -> anything.html (same directory)."""
    name = "index.html" if path.name == "README.md" else path.stem + ".html"
    return path.with_name(name)


def load_pages() -> list[Page]:
    sources = sorted(
        PurePosixPath(path.relative_to(SOURCE).as_posix())
        for path in SOURCE.rglob("*.md")
    )
    order = {name: position for position, name in enumerate(NAV_ORDER)}
    sources.sort(key=lambda source: (order.get(str(source), len(order)), str(source)))

    pages = []
    for source in sources:
        lines = (SOURCE / source).read_text(encoding="utf-8").splitlines()
        renderer = BlockRenderer(source)
        body = renderer.render(lines)
        titles = [heading.text for heading in renderer.headings if heading.level == 1]
        title = re.sub(r"<[^>]+>", "", titles[0]) if titles else source.stem
        pages.append(Page(source, html.unescape(title), body, renderer.headings))
    return pages


def relative_href(target: PurePosixPath, current: PurePosixPath) -> str:
    """Link from the page ``current`` to the page ``target`` (both relative to the docs
    root)."""
    depth = len(current.parent.parts)
    return "../" * depth + str(target)


def render_nav(pages: list[Page], current: Page) -> str:
    items = []
    for page in pages:
        nested = len(page.source.parts) > 1
        is_section_index = page.source.name == "README.md"
        classes = ["nav-link"]
        if nested and not is_section_index:
            classes.append("nested")
        if page is current:
            classes.append("active")
        href = relative_href(page.output, current.output)
        current_attr = ' aria-current="page"' if page is current else ""
        items.append(
            f'<li><a class="{" ".join(classes)}" href="{href}"{current_attr}>'
            f"{html.escape(page.title)}</a></li>"
        )
    return "\n".join(items)


def render_toc(page: Page) -> str:
    sections = [heading for heading in page.headings if heading.level == 2]
    if len(sections) < 3:
        return ""
    links = "\n".join(
        f'<li><a href="#{heading.anchor}">{heading.text}</a></li>'
        for heading in sections
    )
    return (
        '<nav class="toc" aria-label="On this page">\n'
        '<div class="toc-title">On this page</div>\n'
        f"<ul>\n{links}\n</ul>\n</nav>"
    )


def render_page(page: Page, pages: list[Page]) -> str:
    root = "../" * len(page.output.parent.parts)
    title = html.escape(page.title)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · User guide · {SITE_TITLE}</title>
<link rel="icon" href="/assets/logo.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/05-fonts.css">
<link rel="stylesheet" href="{root}docs.css">
<script src="/assets/01-theme.js"></script>
</head>
<body>
<!-- Generated from docs/user/{page.source} by scripts/dev/gen_user_docs_html.py. -->
<header class="topbar">
<a class="brand" href="/"><img src="/assets/logo.svg" alt="" width="26" height="26">
<span>{SITE_TITLE}</span></a>
<span class="topbar-section">User guide</span>
<nav class="topbar-links">
<a href="/">Home</a>
<a href="/dashboard">Workspace</a>
<button type="button" class="theme-toggle" onclick="window.mspToggleTheme()"
 aria-label="Switch light or dark theme" title="Switch light / dark theme">◐</button>
</nav>
</header>
<div class="layout">
<aside class="sidebar">
<nav aria-label="User guide">
<ul>
{render_nav(pages, page)}
</ul>
</nav>
</aside>
<main class="content">
{render_toc(page)}
<article>
{page.body}
</article>
</main>
</div>
</body>
</html>
"""


STYLESHEET = """\
/* User guide (generated by scripts/dev/gen_user_docs_html.py; edit the script, not this
   file). Colors follow the platform design system (frontend/assets/10-app.css). */
:root {
  --bg: #f6f5ef; --surface: #fbfbf7; --sidebar: #efeee6; --subtle: #ecebe2;
  --border: #e0dfd5; --text: #1f231f; --muted: #6a6f66; --accent: #c94b29;
  --green: #3e684d; --soft-green: #e4e9dc;
}
[data-bs-theme="dark"] {
  --bg: #141815; --surface: #1b201c; --sidebar: #181c19; --subtle: #232924;
  --border: #2f3630; --text: #e7eae3; --muted: #9aa196; --accent: #e0714f;
  --green: #8dbb98; --soft-green: #25302a;
}
* { box-sizing: border-box; }
html { scroll-padding-top: 4.5rem; }
body {
  margin: 0; background: var(--bg); color: var(--text);
  font: 15px/1.65 "Inter", system-ui, -apple-system, "Segoe UI", sans-serif;
}
a { color: var(--green); }
a:hover { color: var(--accent); }
.topbar {
  position: sticky; top: 0; z-index: 10; display: flex; align-items: center;
  gap: 1rem; padding: .7rem 1.5rem; background: var(--surface);
  border-bottom: 1px solid var(--border);
}
.brand {
  display: flex; align-items: center; gap: .55rem; color: var(--text);
  text-decoration: none; font-weight: 600;
}
.topbar-section {
  color: var(--muted); border-left: 1px solid var(--border); padding-left: 1rem;
}
.topbar-links { margin-left: auto; display: flex; align-items: center; gap: 1.1rem; }
.topbar-links a { color: var(--text); text-decoration: none; font-size: .92rem; }
.topbar-links a:hover { color: var(--accent); }
.theme-toggle {
  border: 1px solid var(--border); background: transparent; color: var(--text);
  border-radius: 6px; width: 2rem; height: 2rem; cursor: pointer; font-size: 1rem;
}
.layout {
  display: grid; grid-template-columns: 260px minmax(0, 1fr); min-height: 100vh;
}
.sidebar {
  background: var(--sidebar); border-right: 1px solid var(--border);
  padding: 1.25rem .75rem;
}
.sidebar nav { position: sticky; top: 4.5rem; }
.sidebar ul { list-style: none; margin: 0; padding: 0; }
.nav-link {
  display: block; padding: .35rem .75rem; border-radius: 6px; color: var(--text);
  text-decoration: none; font-size: .92rem;
}
.nav-link.nested { padding-left: 1.75rem; color: var(--muted); }
.nav-link:hover { background: var(--subtle); color: var(--text); }
.nav-link.active { background: var(--soft-green); color: var(--green); font-weight: 600; }
.content { padding: 2rem 3rem 4rem; max-width: 1100px; }
.toc {
  float: right; width: 230px; margin: 0 0 1.5rem 2rem; padding: .9rem 1rem;
  background: var(--surface); border: 1px solid var(--border); border-radius: 8px;
  font-size: .85rem;
}
.toc-title {
  font-size: .72rem; letter-spacing: .08em; text-transform: uppercase;
  color: var(--muted); margin-bottom: .4rem;
}
.toc ul { margin: 0; padding-left: 1rem; }
h1, h2, h3 { line-height: 1.25; }
h1 {
  font: 400 2.6rem/1.1 "Instrument Serif", Georgia, serif; margin: 0 0 1.25rem;
}
h2 {
  font: 400 1.8rem/1.2 "Instrument Serif", Georgia, serif; margin: 2.5rem 0 .75rem;
  padding-top: .5rem; border-top: 1px solid var(--border);
}
h3 { font-size: 1.1rem; margin: 1.75rem 0 .5rem; }
code, pre { font-family: "JetBrains Mono", ui-monospace, monospace; font-size: .86em; }
code { background: var(--subtle); padding: .1em .35em; border-radius: 4px; }
pre {
  background: var(--surface); border: 1px solid var(--border); border-radius: 8px;
  padding: .9rem 1rem; overflow-x: auto; line-height: 1.5;
}
pre code { background: none; padding: 0; }
blockquote {
  margin: 1rem 0; padding: .6rem 1rem; border-left: 3px solid var(--green);
  background: var(--soft-green); border-radius: 0 6px 6px 0; color: var(--muted);
}
blockquote p { margin: .25rem 0; }
.table-wrap { overflow-x: auto; margin: 1rem 0 1.5rem; }
table {
  border-collapse: collapse; width: 100%; font-size: .88rem;
  background: var(--surface);
}
th, td {
  border: 1px solid var(--border); padding: .45rem .65rem; text-align: left;
  vertical-align: top;
}
th { background: var(--subtle); font-weight: 600; }
li { margin: .2rem 0; }
hr { border: 0; border-top: 1px solid var(--border); margin: 2rem 0; }
@media (max-width: 900px) {
  .layout { grid-template-columns: 1fr; }
  .sidebar { border-right: 0; border-bottom: 1px solid var(--border); }
  .sidebar nav { position: static; }
  .content { padding: 1.5rem 1.25rem 3rem; }
  .toc { float: none; width: auto; margin: 0 0 1.5rem; }
  .topbar-section { display: none; }
}
"""


# --- output ---------------------------------------------------------------------------


def build() -> dict[PurePosixPath, str]:
    """Every generated file (path relative to frontend/static/docs) and its content."""
    pages = load_pages()
    files = {page.output: render_page(page, pages) for page in pages}
    files[PurePosixPath("docs.css")] = STYLESHEET
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 if the generated files are out of date",
    )
    args = parser.parse_args()

    files = build()
    existing = {
        PurePosixPath(path.relative_to(OUT).as_posix())
        for path in OUT.rglob("*")
        if path.is_file()
    }
    stale = existing - set(files)
    changed = [
        path
        for path, content in files.items()
        if not (OUT / path).is_file()
        or (OUT / path).read_text(encoding="utf-8") != content
    ]

    if args.check:
        if changed or stale:
            for path in sorted(changed + sorted(stale)):
                print(f"out of date: frontend/static/docs/{path}")
            print("Run: python3 scripts/dev/gen_user_docs_html.py")
            return 1
        print("frontend/static/docs is up to date")
        return 0

    for path in stale:
        (OUT / path).unlink()
    for path in changed:
        target = OUT / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(files[path], encoding="utf-8")
    print(f"wrote {len(changed)} file(s), removed {len(stale)} to frontend/static/docs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
