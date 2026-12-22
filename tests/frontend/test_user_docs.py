"""The HTML user guide: generated from docs/user, public at /docs/, linked from the
homepage."""

import importlib.util
import json
import re
import sys
from functools import cache
from pathlib import Path, PurePosixPath

import plotly

from frontend.layouts.shell import serve_layout
from frontend.pages import landing
from frontend.user_docs import DOCS_FOLDER, DOCS_URL

ROOT = Path(__file__).resolve().parents[2]


@cache
def _generator():
    path = ROOT / "scripts" / "dev" / "gen_user_docs_html.py"
    spec = importlib.util.spec_from_file_location("gen_user_docs_html", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


# --- generated pages ------------------------------------------------------------------


def test_generated_pages_are_up_to_date():
    generated = _generator().build()
    for path, content in generated.items():
        on_disk = (DOCS_FOLDER / path).read_text(encoding="utf-8")
        assert on_disk == content, f"run scripts/dev/gen_user_docs_html.py ({path})"


def test_every_markdown_page_has_an_html_page():
    sources = sorted((ROOT / "docs" / "user").rglob("*.md"))
    for source in sources:
        relative = source.relative_to(ROOT / "docs" / "user")
        name = "index.html" if relative.name == "README.md" else relative.stem + ".html"
        assert (DOCS_FOLDER / relative.parent / name).is_file(), relative


def test_internal_links_resolve():
    for page in DOCS_FOLDER.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        for href in re.findall(r'href="([^"#]+)(?:#[^"]*)?"', text):
            if href.startswith(("/", "http://", "https://")):
                continue
            assert (page.parent / href).resolve().is_file(), f"{page.name}: {href}"


# --- Markdown conversion --------------------------------------------------------------


def test_markdown_subset_is_converted():
    generator = _generator()
    renderer = generator.BlockRenderer(PurePosixPath("guide.md"))
    markdown = [
        "# Title",
        "",
        "Text with **bold**, *italic*, `a<b>` and [a link](other.md#part).",
        "",
        "1. **First.** Continued",
        "   on the next line.",
        "   - nested",
        "2. Second",
        "",
        "| A | B |",
        "|---|---|",
        "| 1 | 2 |",
        "",
        "> quoted",
        "",
        "    code <here>",
    ]
    body = renderer.render(markdown)

    assert '<h1 id="title">Title</h1>' in body
    assert "<strong>bold</strong>" in body and "<em>italic</em>" in body
    assert "<code>a&lt;b&gt;</code>" in body
    assert '<a href="other.html#part">a link</a>' in body
    assert "<ol>" in body and "<ul>\n<li>nested</li>\n</ul>" in body
    assert "<th>A</th>" in body and "<td>2</td>" in body
    assert "<blockquote>" in body
    assert "<pre><code>code &lt;here&gt;</code></pre>" in body


def test_links_outside_the_user_docs_become_text():
    generator = _generator()
    page = PurePosixPath("README.md")
    assert generator.rewrite_link("../developer/", page) is None
    assert generator.rewrite_link("parameters/README.md", page) == (
        "parameters/index.html"
    )
    assert generator.rewrite_link("https://docs.abinit.org/", page) == (
        "https://docs.abinit.org/"
    )


def test_raw_html_is_escaped_in_text():
    generator = _generator()
    rendered = generator.render_inline("<script>x</script>", PurePosixPath("a.md"))
    assert "<script>" not in rendered


# --- route and links ------------------------------------------------------------------


def test_docs_are_public(client):
    response = client.get(DOCS_URL)
    assert response.status_code == 200
    assert "text/html" in response.content_type
    assert "User documentation" in response.get_data(as_text=True)

    nested = client.get(f"{DOCS_URL}parameters/qe.html")
    assert nested.status_code == 200
    assert client.get(f"{DOCS_URL}parameters/").status_code == 200
    assert client.get(f"{DOCS_URL}docs.css").status_code == 200


def test_docs_root_redirects_and_unknown_pages_404(client):
    redirect = client.get("/docs")
    assert redirect.status_code == 308
    assert redirect.headers["Location"].endswith(DOCS_URL)
    assert client.get(f"{DOCS_URL}missing.html").status_code == 404
    assert client.get(f"{DOCS_URL}../app.py").status_code == 404


def test_docs_keep_security_headers(client):
    response = client.get(DOCS_URL)
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_homepage_links_to_the_guide(app):
    with app.server.test_request_context("/"):
        assert DOCS_URL in _render(serve_layout())  # public header
        assert DOCS_URL in _render(landing.layout())  # hero
