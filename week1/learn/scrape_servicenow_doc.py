#!/usr/bin/env python3
"""
Scrape a ServiceNow documentation page (servicenow.com/docs/r/...) into
structured JSON and Markdown.

Usage
-----
    python scrape_servicenow_doc.py                         # the default page
    python scrape_servicenow_doc.py <url> --out-dir out
    python scrape_servicenow_doc.py --render always         # force a headless browser
    python scrape_servicenow_doc.py --html-file saved.html  # parse a saved copy
    python scrape_servicenow_doc.py --selector "article"    # override content root

Install
-------
    pip install requests beautifulsoup4
    # Only needed if the page turns out to be rendered by JavaScript:
    pip install playwright && playwright install chromium

How it works
------------
1. Fetch the page with plain HTTP (fast).
2. If that fails, or the HTML has no usable article content (typical of
   JavaScript-rendered pages), re-fetch with headless Chromium (--render auto).
3. Find the main content element, drop navigation/scripts, and walk it into
   blocks: headings, paragraphs, nested lists, definition lists, tables, code.
4. Write <slug>.json and <slug>.md into the output directory.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup, NavigableString, Tag
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DEFAULT_URL = (
    "https://www.servicenow.com/docs/r/servicenow-platform/"
    "configuration-management-database-cmdb/data-manager-get-started-wrkspc.html"
)
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36"
)

# Tried in order; the match with the most text wins. Falls back to <body>.
CONTENT_SELECTORS = ["article", "main", "[role='main']", "#content", ".content"]
NOISE_TAGS = ["script", "style", "noscript", "svg", "template", "iframe",
              "button", "form", "nav", "aside"]
NOISE_ROLES = "[role='navigation'], [role='banner'], [role='contentinfo']"
HEADING_RE = re.compile(r"^h[1-6]$")
BLOCK_NAMES = ["p", "ul", "ol", "dl", "table", "pre", "blockquote", "div",
               "section", "article", "figure", "h1", "h2", "h3", "h4", "h5", "h6"]
LIST_NAMES = ["ul", "ol", "dl"]
MIN_TEXT = 200  # fewer characters than this = "no real content found"


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------
def fetch_static(url: str) -> bytes:
    session = requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    })
    retry = Retry(total=3, backoff_factor=1.0,
                  status_forcelist=(429, 500, 502, 503, 504))
    session.mount("https://", HTTPAdapter(max_retries=retry))
    resp = session.get(url, timeout=30)
    resp.raise_for_status()
    return resp.content


# JavaScript that sees through (open) shadow roots.
_DEEP_HELPERS = """
const VOID = new Set(['area','base','br','col','embed','hr','img','input','link','meta','source','track','wbr']);
const SKIP = new Set(['script','style','noscript','template']);
const esc = s => s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
const escAttr = s => esc(s).replace(/"/g,'&quot;');
function ser(n) {
  if (n.nodeType === 3) return esc(n.textContent);
  if (n.nodeType === 11) return Array.from(n.childNodes).map(ser).join('');
  if (n.nodeType !== 1) return '';
  const tag = n.tagName.toLowerCase();
  if (SKIP.has(tag)) return '';
  const attrs = Array.from(n.attributes).map(a => ' ' + a.name + '="' + escAttr(a.value) + '"').join('');
  if (VOID.has(tag)) return '<' + tag + attrs + '>';
  let inner = '';
  if (n.shadowRoot) inner += ser(n.shadowRoot);
  inner += Array.from(n.childNodes).map(ser).join('');
  return '<' + tag + attrs + '>' + inner + '</' + tag + '>';
}
function deep(n, st) {
  if (n.nodeType === 3) { st.len += n.textContent.trim().length; st.text.push(n.textContent); return; }
  if (n.nodeType !== 1 && n.nodeType !== 11) return;
  if (n.nodeType === 1) {
    const t = n.tagName.toLowerCase();
    if (SKIP.has(t)) return;
    if (t === 'h1') st.h1++;
  }
  if (n.shadowRoot) deep(n.shadowRoot, st);
  n.childNodes.forEach(c => deep(c, st));
}
function stats() { const st = {len: 0, h1: 0, text: []}; deep(document.documentElement, st); return st; }
"""
_DEEP_READY_JS = "() => {" + _DEEP_HELPERS + "const s = stats(); return s.h1 > 0 && s.len > 500; }"
_DEEP_TEXT_JS = "() => {" + _DEEP_HELPERS + "return stats().text.join(' '); }"
_DEEP_HTML_JS = "() => {" + _DEEP_HELPERS + "return '<!DOCTYPE html>' + ser(document.documentElement); }"


def fetch_rendered(url: str, timeout_ms: int = 45_000) -> str:
    """Render with headless Chromium in a worker thread.

    Playwright's sync API refuses to run inside a running asyncio loop (Jupyter,
    IPython, async apps), so the browser always runs in its own thread.
    """
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_fetch_rendered_sync, url, timeout_ms).result()


def _fetch_rendered_sync(url: str, timeout_ms: int) -> str:
    loop = None
    if sys.platform == "win32":
        # Jupyter can set a Selector loop policy on Windows, which cannot spawn
        # the browser subprocess. Give this thread a Proactor loop explicitly.
        import asyncio
        loop = asyncio.ProactorEventLoop()
        asyncio.set_event_loop(loop)
    try:
        return _render_with_playwright(url, timeout_ms)
    finally:
        if loop is not None:
            loop.close()


def _render_with_playwright(url: str, timeout_ms: int) -> str:
    try:
        from playwright.sync_api import TimeoutError as PWTimeout
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "This page needs a headless browser. Install it with:\n"
            "    pip install playwright && playwright install chromium"
        ) from exc

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_context(user_agent=USER_AGENT, locale="en-US").new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            # SPA built from web components: content lives in shadow roots, which
            # page.content() and innerText skip. Wait on, and serialize, the
            # flattened DOM instead.
            try:
                page.wait_for_function(_DEEP_READY_JS, polling=500, timeout=timeout_ms)
            except PWTimeout:
                snippet = clean(page.evaluate(_DEEP_TEXT_JS))[:300]
                log(f"Timed out waiting for the app to render. Page text so far: {snippet!r}")
            try:
                page.wait_for_load_state("networkidle", timeout=10_000)
            except PWTimeout:
                pass
            page.wait_for_timeout(1000)  # let late-rendering bits settle
            return page.evaluate(_DEEP_HTML_JS)
        finally:
            browser.close()


# --------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------
def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def text_len(el: Tag) -> int:
    return len(clean(el.get_text(" ")))


def wrap(inner: str, mark: str) -> str:
    """Wrap in markdown emphasis without letting spaces end up inside the marks."""
    core = inner.strip()
    if not core:
        return inner
    lead = inner[: len(inner) - len(inner.lstrip())]
    trail = inner[len(inner.rstrip()):]
    return f"{lead}{mark}{core}{mark}{trail}"


def inline(node: Tag, base_url: str, skip_lists: bool = False) -> str:
    """Render the inline content of a node as markdown-ish text."""
    parts: list[str] = []
    for child in node.children:
        if type(child) is NavigableString:  # excludes comments, doctype, etc.
            parts.append(str(child))
            continue
        if not isinstance(child, Tag):
            continue
        name = child.name
        if name in NOISE_TAGS:
            continue
        if skip_lists and name in LIST_NAMES:
            continue
        if name == "br":
            parts.append(" ")
        elif name == "a":
            text = clean(inline(child, base_url, skip_lists))
            href = (child.get("href") or "").strip()
            if text and href and not href.lower().startswith(("javascript:", "mailto:", "tel:")):
                parts.append(f"[{text}]({urljoin(base_url, href)})")
            else:
                parts.append(text)
        elif name in ("strong", "b"):
            parts.append(wrap(inline(child, base_url, skip_lists), "**"))
        elif name in ("em", "i"):
            parts.append(wrap(inline(child, base_url, skip_lists), "*"))
        elif name in ("code", "kbd", "samp", "tt"):
            parts.append(wrap(inline(child, base_url, skip_lists), "`"))
        elif name == "abbr":
            # ServiceNow's menu paths use <abbr title="and then">&gt;</abbr>
            if (child.get("title") or "").strip().lower() == "and then":
                parts.append(" > ")
            else:
                parts.append(inline(child, base_url, skip_lists))
        elif name == "img":
            src = (child.get("src") or "").strip()
            if src and not src.startswith("data:"):
                parts.append(f"![{clean(child.get('alt'))}]({urljoin(base_url, src)})")
        else:
            parts.append(inline(child, base_url, skip_lists))
    return "".join(parts)


# --------------------------------------------------------------------------
# Block parsing
# --------------------------------------------------------------------------
def nearest_list_parent(el: Tag) -> Tag | None:
    return el.find_parent(LIST_NAMES)


def make_list(el: Tag, base_url: str) -> dict:
    return dl_block(el, base_url) if el.name == "dl" else list_block(el, base_url)


def list_block(el: Tag, base_url: str) -> dict:
    items = []
    for li in el.find_all("li", recursive=False):
        children = [
            make_list(sub, base_url)
            for sub in li.find_all(LIST_NAMES)
            if nearest_list_parent(sub) is el
        ]
        items.append({
            "text": clean(inline(li, base_url, skip_lists=True)),
            "children": children,
        })
    return {"type": "list", "ordered": el.name == "ol", "items": items}


def iter_dl_nodes(dl: Tag):
    for child in dl.children:
        if not isinstance(child, Tag):
            continue
        if child.name in ("dt", "dd"):
            yield child
        elif child.name == "div":  # HTML5 allows dt/dd groups wrapped in a div
            for sub in child.children:
                if isinstance(sub, Tag) and sub.name in ("dt", "dd"):
                    yield sub


def dl_block(dl: Tag, base_url: str) -> dict:
    """A definition list becomes a bullet list: **term**: description."""
    items: list[dict] = []
    current: dict | None = None
    for node in iter_dl_nodes(dl):
        if node.name == "dt":
            term = clean(inline(node, base_url, skip_lists=True))
            current = {"text": f"**{term}**" if term else "", "children": []}
            items.append(current)
            continue
        if current is None:
            current = {"text": "", "children": []}
            items.append(current)
        desc = clean(inline(node, base_url, skip_lists=True))
        if desc:
            current["text"] = f"{current['text']}: {desc}" if current["text"] else desc
        current["children"].extend(
            make_list(sub, base_url)
            for sub in node.find_all(LIST_NAMES)
            if nearest_list_parent(sub) is dl
        )
    return {"type": "list", "ordered": False, "items": items}


def table_block(table: Tag, base_url: str) -> dict:
    rows = []
    for tr in table.find_all("tr"):
        if tr.find_parent("table") is not table:  # row of a nested table
            continue
        cells = [clean(inline(c, base_url)) for c in tr.find_all(["th", "td"], recursive=False)]
        if cells:
            rows.append(cells)
    first = table.find("tr")
    header = bool(first and first.find("th") and not first.find("td"))
    caption = table.find("caption")
    return {"type": "table", "header": header, "rows": rows,
            "caption": clean(caption.get_text(" ")) if caption else ""}


def parse_blocks(root: Tag, base_url: str) -> list[dict]:
    blocks: list[dict] = []

    def add_paragraph(text: str) -> None:
        if text:
            blocks.append({"type": "paragraph", "text": text})

    def walk(node: Tag) -> None:
        for child in node.children:
            if type(child) is NavigableString:
                add_paragraph(clean(str(child)))
                continue
            if not isinstance(child, Tag) or child.name in NOISE_TAGS:
                continue
            name = child.name
            if HEADING_RE.match(name):
                text = clean(inline(child, base_url))
                if text:
                    blocks.append({"type": "heading", "level": int(name[1]),
                                   "text": text, "id": child.get("id")})
            elif name == "p":
                add_paragraph(clean(inline(child, base_url)))
            elif name in ("ul", "ol", "dl"):
                blocks.append(make_list(child, base_url))
            elif name == "table":
                blocks.append(table_block(child, base_url))
            elif name == "pre":
                code = child.get_text().strip("\n")
                if code.strip():
                    blocks.append({"type": "code", "text": code})
            elif name == "blockquote":
                text = clean(inline(child, base_url))
                if text:
                    blocks.append({"type": "quote", "text": text})
            elif child.find(BLOCK_NAMES):
                walk(child)  # container (div, section, ...) holding real blocks
            else:
                add_paragraph(clean(inline(child, base_url)))

    walk(root)
    return blocks


# --------------------------------------------------------------------------
# Markdown rendering
# --------------------------------------------------------------------------
def render_list(block: dict, indent: int = 0) -> list[str]:
    lines = []
    for i, item in enumerate(block["items"], 1):
        marker = f"{i}." if block["ordered"] else "-"
        lines.append(f"{' ' * indent}{marker} {item['text']}".rstrip())
        for child in item["children"]:
            lines.extend(render_list(child, indent + 4))
    return lines


def render_table(block: dict) -> str:
    rows = block["rows"]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    norm = [[c.replace("|", "\\|") for c in r] + [""] * (width - len(r)) for r in rows]
    head, body = (norm[0], norm[1:]) if block["header"] else ([""] * width, norm)
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join([" --- "] * width) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in body]
    caption = f"*{block['caption']}*\n\n" if block["caption"] else ""
    return caption + "\n".join(lines)


def render_blocks(blocks: list[dict]) -> str:
    out = []
    for b in blocks:
        kind = b["type"]
        if kind == "heading":
            out.append("#" * b["level"] + " " + b["text"])
        elif kind == "paragraph":
            out.append(b["text"])
        elif kind == "quote":
            out.append("> " + b["text"])
        elif kind == "code":
            out.append("```\n" + b["text"] + "\n```")
        elif kind == "list":
            out.append("\n".join(render_list(b)))
        elif kind == "table":
            out.append(render_table(b))
    return "\n\n".join(s for s in out if s).strip() + "\n"


def build_sections(blocks: list[dict]) -> list[dict]:
    sections: list[dict] = []
    current: dict = {"heading": None, "level": None, "id": None, "blocks": []}

    def flush() -> None:
        if current["heading"] is not None or current["blocks"]:
            sections.append({
                "heading": current["heading"],
                "level": current["level"],
                "id": current["id"],
                "content_markdown": render_blocks(current["blocks"]).strip(),
            })

    for b in blocks:
        if b["type"] == "heading":
            flush()
            current = {"heading": b["text"], "level": b["level"],
                       "id": b.get("id"), "blocks": []}
        else:
            current["blocks"].append(b)
    flush()
    return sections


# --------------------------------------------------------------------------
# Page-level extraction
# --------------------------------------------------------------------------
def extract_head(soup: BeautifulSoup) -> dict:
    meta: dict[str, str] = {}
    for m in soup.find_all("meta"):
        key = m.get("name") or m.get("property") or m.get("itemprop")
        val = m.get("content")
        if key and val:
            meta.setdefault(key, val)
    json_ld = []
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            json_ld.append(json.loads(s.string or ""))
        except (ValueError, TypeError):
            pass
    canonical = soup.find("link", rel="canonical")
    return {
        "title": clean(soup.title.get_text()) if soup.title else "",
        "canonical_url": canonical.get("href") if canonical else None,
        "meta": meta,
        "json_ld": json_ld,
    }


def pick_root(soup: BeautifulSoup, selector: str | None) -> Tag | None:
    if selector:
        matches = soup.select(selector)
        return max(matches, key=text_len) if matches else None
    for sel in CONTENT_SELECTORS:
        matches = soup.select(sel)
        if matches:
            best = max(matches, key=text_len)
            if text_len(best) >= MIN_TEXT:
                return best
    body = soup.body or soup
    for tag in body.find_all(["header", "footer"]):  # site chrome, only when falling back
        tag.decompose()
    return body


def describe(el: Tag) -> str:
    desc = el.name
    if el.get("id"):
        desc += f"#{el['id']}"
    if el.get("class"):
        desc += "." + ".".join(el["class"])
    return desc


def collect_links(root: Tag, base_url: str) -> list[dict]:
    seen, out = set(), []
    for a in root.find_all("a", href=True):
        href = urljoin(base_url, a["href"].strip())
        if urlparse(href).scheme not in ("http", "https"):
            continue
        text = clean(a.get_text(" "))
        if (text, href) not in seen:
            seen.add((text, href))
            out.append({"text": text, "href": href})
    return out


def extract(html: bytes | str, url: str, selector: str | None, method: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    head = extract_head(soup)  # before scripts/meta-bearing tags are stripped

    for tag in soup.find_all(NOISE_TAGS):
        tag.decompose()
    for tag in soup.select(NOISE_ROLES):
        tag.decompose()
    for tag in soup.select("img[alt*='Loading application']"):  # SPA splash image
        tag.decompose()

    root = pick_root(soup, selector)
    result = {
        "url": url,
        "scraped_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fetch_method": method,
        "content_selector": describe(root) if root else None,
        **head,
        "h1": [], "headings": [], "sections": [], "tables": [], "links": [],
        "text": "", "text_length": 0, "markdown": "",
    }
    if root is None:
        return result

    blocks = parse_blocks(root, url)
    text = clean(root.get_text(" "))
    result.update({
        "h1": [b["text"] for b in blocks if b["type"] == "heading" and b["level"] == 1],
        "headings": [{"level": b["level"], "text": b["text"], "id": b.get("id")}
                     for b in blocks if b["type"] == "heading"],
        "sections": build_sections(blocks),
        "tables": [b["rows"] for b in blocks if b["type"] == "table"],
        "links": collect_links(root, url),
        "text": text,
        "text_length": len(text),
        "markdown": render_blocks(blocks),
    })
    return result


def looks_complete(result: dict) -> bool:
    return result["text_length"] >= MIN_TEXT and bool(result["h1"])


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def slug_for(url: str) -> str:
    last = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    return re.sub(r"[^A-Za-z0-9._-]+", "-", re.sub(r"\.html?$", "", last)) or "page"


def scrape(url: str = DEFAULT_URL, render: str = "auto", selector: str | None = None,
           html_file: str | None = None) -> tuple[dict, bytes | str]:
    """Fetch and parse a page. Returns (result dict, raw html)."""
    if html_file:
        html: bytes | str = Path(html_file).read_bytes()
        method = "file"
    elif render == "always":
        html, method = fetch_rendered(url), "playwright"
    else:
        try:
            html, method = fetch_static(url), "requests"
        except requests.RequestException as exc:
            if render == "never":
                raise
            log(f"Plain HTTP fetch failed ({exc}); trying a headless browser.")
            html, method = fetch_rendered(url), "playwright"

    result = extract(html, url, selector, method)

    if method == "requests" and render == "auto" and not looks_complete(result):
        log("Static HTML has no usable article content; re-fetching with a headless browser.")
        html, method = fetch_rendered(url), "playwright"
        result = extract(html, url, selector, method)

    return result, html


def scrape_to_markdown(url: str, render: str = "auto", selector: str | None = None) -> str:
    """Return the page's main content as a Markdown string.

    render: "auto" (headless browser only if needed), "always", or "never".
    selector: optional CSS selector for the content root.
    Raises requests.RequestException / RuntimeError on fetch failure and
    ValueError if no content could be found.
    """
    result, _ = scrape(url, render, selector)
    if result["text_length"] == 0:
        raise ValueError(f"No content found at {url}")
    return result["markdown"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Scrape a ServiceNow docs page to JSON + Markdown.")
    ap.add_argument("url", nargs="?", default=DEFAULT_URL, help="page URL (default: the CMDB Data Manager page)")
    ap.add_argument("-o", "--out-dir", default="output", help="output directory (default: ./output)")
    ap.add_argument("--render", choices=["auto", "always", "never"], default="auto",
                    help="headless browser use: auto = only if plain HTTP yields no content")
    ap.add_argument("--selector", help="CSS selector for the content root (overrides auto-detection)")
    ap.add_argument("--html-file", help="parse a saved HTML file instead of fetching (URL is used for links)")
    ap.add_argument("--save-html", action="store_true", help="also save the raw HTML that was parsed")
    ap.add_argument("--print", dest="print_md", action="store_true", help="print the Markdown to stdout")
    args = ap.parse_args(argv)

    try:
        result, html = scrape(args.url, args.render, args.selector, args.html_file)
    except (requests.RequestException, RuntimeError, OSError) as exc:
        log(f"Error: {exc}")
        return 1

    if result["text_length"] == 0:
        log("Error: no content found. Try --render always, --selector, or --save-html to inspect the page.")
        return 2
    if not looks_complete(result):
        log("Warning: content looks thin or has no <h1>; check the output (try --selector).")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = slug_for(args.url)
    (out_dir / f"{slug}.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / f"{slug}.md").write_text(result["markdown"], encoding="utf-8")
    if args.save_html:
        raw = html if isinstance(html, bytes) else html.encode("utf-8")
        (out_dir / f"{slug}.html").write_bytes(raw)

    log(f"Fetched via {result['fetch_method']}; content root: {result['content_selector']}; "
        f"{len(result['sections'])} sections, {len(result['tables'])} tables, {len(result['links'])} links.")
    log(f"Wrote {out_dir / (slug + '.json')} and {out_dir / (slug + '.md')}")
    if args.print_md:
        print(result["markdown"])
    return 0


if __name__ == "__main__":
    sys.exit(main())