#!/usr/bin/env python3
"""Snapshot official design/accessibility text for the read-only library MCP.

Downloads documents, never executes remote scripts. Images, videos and interactive
examples remain linked to the publisher; this is a dated textual snapshot.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from lxml import html

if __package__:
    from .build_library import MarkdownConverter, clean_text, integrate_official_catalog, slugify
else:
    from build_library import MarkdownConverter, clean_text, integrate_official_catalog, slugify


ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR: Path | None = None
COLLECTIONS = [
    {"id": "apple-human-interface-guidelines", "title": "Apple Human Interface Guidelines",
     "publisher": "Apple", "kind": "apple", "seeds": ["https://developer.apple.com/design/human-interface-guidelines"],
     "prefixes": ["https://developer.apple.com/design/human-interface-guidelines"]},
    {"id": "google-material-design-3", "title": "Google Material Design 3",
     "publisher": "Google", "kind": "material", "seeds": ["https://m3.material.io/"], "prefixes": []},
    {"id": "google-android-design", "title": "Google Design for Android and Compose Accessibility",
     "publisher": "Google", "kind": "html",
     "seeds": ["https://developer.android.com/design/ui/mobile",
               "https://developer.android.com/develop/ui/compose/accessibility",
               "https://developer.android.com/guide/topics/ui/accessibility/apps",
               "https://developer.android.com/guide/topics/ui/accessibility/views/apps-views",
               "https://developer.android.com/develop/ui/compose/designsystems/material3"],
     "prefixes": ["https://developer.android.com/design/ui/mobile",
                  "https://developer.android.com/develop/ui/compose/accessibility",
                  "https://developer.android.com/guide/topics/ui/accessibility"]},
    {"id": "w3c-wcag-2-2", "title": "W3C WCAG 2.2 and Understanding WCAG 2.2",
     "publisher": "W3C", "kind": "html",
     "seeds": ["https://www.w3.org/TR/WCAG22/", "https://www.w3.org/WAI/WCAG22/Understanding/"],
     "prefixes": ["https://www.w3.org/WAI/WCAG22/Understanding/"]},
    {"id": "w3c-aria-authoring-practices", "title": "W3C ARIA Authoring Practices Guide (APG)",
     "publisher": "W3C", "kind": "apg-repository",
     "seeds": ["https://www.w3.org/WAI/ARIA/apg/", "https://www.w3.org/WAI/ARIA/apg/patterns/",
               "https://www.w3.org/WAI/ARIA/apg/practices/"],
     "prefixes": ["https://www.w3.org/WAI/ARIA/apg/patterns/", "https://www.w3.org/WAI/ARIA/apg/practices/"]},
]


def canonical_url(url: str) -> str:
    parts = urlsplit(url)
    path = re.sub(r"\.md$", "", parts.path)
    if parts.netloc == "developer.apple.com":
        path = path.lower()
    if (parts.netloc == "www.w3.org" and path.startswith("/WAI/WCAG22/Understanding/")
            and not path.endswith("/") and not Path(path).suffix):
        path += ".html"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def allowed(url: str, collection: dict) -> bool:
    if re.search(r"[\s{}<>]", url):
        return False  # Repository templates are source text, not crawlable URLs.
    path = urlsplit(url).path
    if Path(path).suffix.lower() not in {"", ".html"}:
        return False
    return url in collection["seeds"] or any(
        url == prefix.rstrip("/") or url.startswith(prefix.rstrip("/") + "/")
        for prefix in collection["prefixes"]
    )


def fetch(url: str) -> tuple[bytes, str]:
    cache = CACHE_DIR / hashlib.sha256(url.encode()).hexdigest() if CACHE_DIR else None
    if cache and cache.exists() and cache.with_suffix(".url").exists():
        return cache.read_bytes(), cache.with_suffix(".url").read_text()
    if cache and cache.with_suffix(".error").exists():
        raise RuntimeError(cache.with_suffix(".error").read_text())
    for attempt in range(4):
        try:
            if urlsplit(url).netloc == "www.w3.org":
                time.sleep(1)
            request = Request(url, headers={"User-Agent": "ai-guide-library/0.1 (local reference snapshot)",
                                            "Accept-Language": "en"})
            with urlopen(request, timeout=45) as response:
                raw, final_url = response.read(), response.geturl()
                if cache:
                    cache.write_bytes(raw)
                    cache.with_suffix(".url").write_text(final_url)
                return raw, final_url
        except Exception as exc:
            if cache and isinstance(exc, HTTPError) and exc.code == 404:
                cache.with_suffix(".error").write_text(f"Could not download {url}: {exc}")
            source_fallback = (isinstance(exc, HTTPError) and exc.code == 429
                               and url.startswith("https://www.w3.org/WAI/WCAG22/Understanding/"))
            if attempt == 3 or isinstance(exc, HTTPError) and exc.code == 404 or source_fallback:
                raise RuntimeError(f"Could not download {url}: {exc}") from exc
            if isinstance(exc, HTTPError) and exc.code == 429:
                retry_after = exc.headers.get("Retry-After", "15")
                time.sleep(int(retry_after) if retry_after.isdigit() else 15)
            else:
                time.sleep(attempt + 1)
    raise AssertionError("unreachable")


class OfficialMarkdownConverter(MarkdownConverter):
    def link(self, target: str, image: bool = False) -> str:
        if "{{" in target or "{%" in target:
            return ""
        return super().link(target, image=image)

    def render(self, node, inline: bool = False) -> str:
        tag = self.tag(node)
        if tag == "dt":
            return "\n\n**" + clean_text(node.text_content()) + "**\n\n"
        if tag == "dd":
            return super().render(node, inline=inline).strip() + "\n\n"
        return super().render(node, inline=inline)


def html_markdown(raw: str, url: str, *, fragment: bool = False) -> tuple[str, str, set[str]]:
    parser = html.HTMLParser()
    doc = (html.fragment_fromstring(raw, create_parent="div", parser=parser) if fragment
           else html.document_fromstring(raw, parser=parser))
    links = {canonical_url(urljoin(url, href)) for href in doc.xpath('.//a[@href]/@href')}
    if not fragment:
        nodes = (doc.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," devsite-article-body ")]')
                 or doc.xpath('//main') or doc.xpath('//body'))
        if not nodes:
            raise ValueError(f"No document body: {url}")
        root = deepcopy(nodes[0])
        headings = doc.xpath('//h1')
        title = clean_text(headings[0].text_content()) if headings else clean_text(doc.xpath('string(//title)'))
    else:
        root, title = doc, ""
    for node in root.xpath('.//script|.//style|.//nav|.//footer|.//noscript|.//svg'):
        node.drop_tree()
    for node in root.xpath('.//*[@href or @src]'):
        for attribute in ("href", "src"):
            if node.get(attribute):
                node.set(attribute, urljoin(url, node.get(attribute)))
    converter = OfficialMarkdownConverter("", "", {}, set())
    body = converter.convert(root)
    if not fragment and (len(clean_text(body)) < 80 or "This website requires JavaScript" in body):
        raise ValueError(f"Empty document or JavaScript shell: {url}")
    if title and not body.startswith("# "):
        body = f"# {title}\n\n{body}"
    return title, body, links


def apple_document(url: str) -> tuple[str, str, set[str], bytes, str]:
    raw, download_url = fetch(url + ".md")
    body = raw.decode("utf-8")
    body = re.sub(r"\A<!--.*?-->\s*", "", body, flags=re.S)
    if not re.match(r"#\s+", body):
        raise ValueError(f"Not an Apple Markdown document: {url}")
    title = body.splitlines()[0][2:].strip()
    links: set[str] = set()

    def replace_link(match):
        href = "/" + match[2] if match[2].startswith("images/") else match[2]
        target = urljoin(url, href)
        links.add(canonical_url(target))
        return f"{match[1]}({target})"

    body = re.sub(r"(!?\[[^\]\n]*\])\(([^)\s]+)\)", replace_link, body)
    return title, body, links, raw, download_url


def wcag_repository_document(url: str) -> tuple[bytes, str]:
    """Read W3C's own version-pinned source when a published explanation is throttled."""
    commit, _ = fetch("https://api.github.com/repos/w3c/wcag/commits/main")
    revision = json.loads(commit)["sha"]
    raw_tree, _ = fetch(f"https://api.github.com/repos/w3c/wcag/git/trees/{revision}?recursive=1")
    filename = Path(urlsplit(url).path).name
    if not filename.endswith(".html"):
        filename += ".html"
    paths = [item["path"] for item in json.loads(raw_tree)["tree"]
             if re.match(r"(?:understanding/(?:(?:20|21|22)/)?|guidelines/)[^/]+\.html$", item["path"])
             and Path(item["path"]).name == filename and item["type"] == "blob"]
    # Shared explanations live at understanding/; historical duplicates may
    # remain under 20/. Otherwise choose the newest source used by WCAG 2.2.
    paths.sort(key=lambda path: (len(Path(path).parts) != 2,
                                -int(Path(path).parts[1]) if Path(path).parts[1].isdigit() else 0))
    if not paths:
        raise ValueError(f"Cannot locate official WCAG source for {url}")
    return fetch(f"https://raw.githubusercontent.com/w3c/wcag/{revision}/{paths[0]}")


def wcag_source_html(raw: bytes) -> str:
    # These are the publication parameters for the explicitly selected WCAG 2.2
    # collection. Preserve the untouched response separately for provenance.
    return re.sub(r"\{\{\s*(versionDecimal|version)\s*\}\}",
                  lambda match: {"versionDecimal": "2.2", "version": "22"}[match[1]],
                  raw.decode("utf-8"))


def material_routes() -> tuple[list[dict], str]:
    raw, _ = fetch("https://m3.material.io/")
    scripts = html.fromstring(raw).xpath('//script[@src]/@src')
    main = next(src for src in scripts if re.search(r"/main\.[^/]+\.js$", src))
    script, _ = fetch(urljoin("https://m3.material.io/", main))
    text = script.decode("utf-8")
    version = re.search(r'carbonVersion:"([^"]+)"', text)[1]
    # Parse the published static route table as JSON, without evaluating JavaScript.
    for match in re.finditer(r"JSON.parse\('((?:\\.|[^'\\])*)'\)", text):
        if "exportedCarbonFileId" in match[1]:
            routes = json.loads(match[1].replace("\\'", "'"))["v"]
            return [route for route in routes if route.get("exportedCarbonFileId")
                    and not route["slug"].startswith("blog")], version
    raise ValueError("Material Design route table unavailable")


def apg_repository_routes() -> tuple[dict[str, str], str]:
    commit, _ = fetch("https://api.github.com/repos/w3c/aria-practices/commits/main")
    revision = json.loads(commit)["sha"]
    raw_tree, _ = fetch(f"https://api.github.com/repos/w3c/aria-practices/git/trees/{revision}?recursive=1")
    routes = {}
    for item in json.loads(raw_tree)["tree"]:
        path = item["path"]
        if item["type"] != "blob" or not path.endswith(".html"):
            continue
        if path == "content/apg-home.html":
            relative = ""
        elif path.startswith(("content/patterns/", "content/practices/")):
            relative = path.removeprefix("content/")
            if re.search(r"(?:-pattern|-practice)\.html$", relative) or relative in {"patterns/patterns.html", "practices/practices.html"}:
                relative = relative.rsplit("/", 1)[0] + "/"
        else:
            continue
        url = "https://www.w3.org/WAI/ARIA/apg/" + relative
        routes[url] = f"https://raw.githubusercontent.com/w3c/aria-practices/{revision}/{path}"
    return routes, revision


def material_document(url: str, route: dict, version: str):
    endpoint = f"https://m3.material.io/_dsm/content/m3/{version}/{route['exportedCarbonFileId']}"
    raw, download_url = fetch(endpoint)
    data = json.loads(raw)
    title = data.get("headerTitle") or data["title"]
    parts = [f"# {title}", data.get("description") or ""]
    limitations = []
    for section in data["sections"]:
        if section.get("isVisible") is False:
            continue
        parts.append(f"## {section['name']}")
        for block in section.get("contentBlocks", []):
            if block.get("isHidden"):
                continue
            if block.get("title"):
                parts.append(f"### {block['title']}")
            for chunk in block.get("contentChunks", []):
                if chunk.get("htmlValue"):
                    parts.append(html_markdown(chunk["htmlValue"], url, fragment=True)[1])
                for key in ("imageUrl", "videoUrl", "codeUrl", "prototypeUrl", "linkUrl"):
                    if chunk.get(key):
                        label = clean_text(chunk.get("altText")) or key
                        parts.append(f"[{label}]({urljoin(url, chunk[key])})")
                if chunk.get("snippetCode"):
                    parts.append("````\n" + chunk["snippetCode"] + "\n````")
                if chunk.get("footer"):
                    parts.append(html_markdown(chunk["footer"], url, fragment=True)[1])
                if chunk.get("contentChunkType") == "RESOURCE":
                    # Preserve the publisher's dynamic resource reference explicitly.
                    # The interactive token/status viewers aren't static article text.
                    limitations.append({"type": chunk.get("libraryModuleType"), "resource": chunk.get("resourceName")})
    if limitations:
        parts.append("## Snapshot coverage\n\nInteractive resource viewers are not rendered in this textual snapshot. "
                     "Consult the original page for token/status tables and interactive specifications.")
    return title, "\n\n".join(part for part in parts if part).strip() + "\n", set(), raw, download_url, limitations


def section_key(collection: dict, url: str) -> str:
    path = urlsplit(url).path
    base = urlsplit(collection["seeds"][0]).path.rstrip("/")
    suffix = path[len(base):] if base and path.lower().startswith(base.lower()) else path
    slug = slugify(suffix, "overview")
    # URL hash prevents long/common slug truncation collisions; stable across refreshes.
    return f"{collection['id']}-{slug}-{hashlib.sha256(url.encode()).hexdigest()[:8]}"


def import_collection(collection: dict, target: Path, retrieved_at: str, workers: int) -> dict:
    root = target / collection["id"]
    root.mkdir()
    routes, version = material_routes() if collection["kind"] == "material" else ([], None)
    route_map = {canonical_url("https://m3.material.io/" + route["slug"]): route for route in routes}
    if collection["kind"] == "apg-repository":
        route_map, version = apg_repository_routes()
    pending = set(route_map) if route_map else set(collection["seeds"])
    visited, records, unavailable = set(), [], []

    def download(url):
        try:
            if collection["kind"] == "apple":
                return (*apple_document(url), [])
            if collection["kind"] == "material":
                return material_document(url, route_map[url], version)
            if collection["kind"] == "apg-repository":
                raw, download_url = fetch(route_map[url])
                try:
                    title, body, _ = html_markdown(raw.decode("utf-8"), download_url)
                except ValueError:
                    if "/examples/" in url:
                        return {"url": url, "reason": "Interactive example without standalone static guidance; consult the original example."}
                    raise
                return title, body, set(), raw, download_url, []
            try:
                raw, download_url = fetch(url)
            except RuntimeError as exc:
                if collection["id"] != "w3c-wcag-2-2" or "HTTP Error 429" not in str(exc):
                    raise
                raw, download_url = wcag_repository_document(url)
            rendered = wcag_source_html(raw) if "raw.githubusercontent.com/w3c/wcag/" in download_url else raw.decode("utf-8")
            title, body, links = html_markdown(rendered, url)
            return title, body, links, raw, download_url, []
        except (RuntimeError, ValueError) as exc:
            if url not in collection["seeds"] and "HTTP Error 404" in str(exc):
                return {"url": url, "reason": str(exc)}
            if (url not in collection["seeds"] and collection["id"] == "w3c-wcag-2-2"
                    and "Cannot locate official WCAG source" in str(exc)):
                return {"url": url, "reason": "Published page returned HTTP 429; " + str(exc)}
            raise

    with ThreadPoolExecutor(max_workers=1 if collection["publisher"] == "W3C" else workers) as pool:
        while pending:
            batch = sorted(pending - visited)
            if not batch:
                break
            pending = set()
            for url, result in zip(batch, pool.map(download, batch)):
                visited.add(url)
                if isinstance(result, dict):
                    unavailable.append(result)
                    continue
                title, body, links, raw, download_url, limitations = result
                section_id = section_key(collection, url)
                suffix = {"apple": "md.txt", "material": "json"}.get(collection["kind"], "html")
                raw_path = root / f"{section_id}.source.{suffix}"
                raw_path.write_bytes(raw)
                path = root / f"{section_id}.md"
                provenance = (f"Source: {url}\nDownloaded from: {download_url}\nRetrieved (UTC): {retrieved_at}\nPublisher: {collection['publisher']}\n"
                              "Coverage: textual snapshot; media and interactive examples remain at the source.\n")
                if "raw.githubusercontent.com/w3c/wcag/" in download_url:
                    provenance += ("This explanation was captured from W3C's official version-pinned repository source "
                                   "because the published page returned HTTP 429. It may differ from the published rendering; "
                                   "the normative WCAG recommendation is captured separately from w3.org.\n")
                    if re.search(rb"\{\{\s*(?:versionDecimal|version)\s*\}\}", raw):
                        provenance += "WCAG publication parameters: versionDecimal=2.2; version=22. Original source retained unchanged.\n"
                if "raw.githubusercontent.com/w3c/aria-practices/" in download_url:
                    provenance += ("Captured from the official W3C ARIA Practices repository at a fixed revision. "
                                   "Source HTML may differ from the published rendering; interactive examples are not executed.\n")
                path.write_text(f"---\nid: {section_id}\nsource_url: {url}\nretrieved_at: {retrieved_at}\n---\n\n"
                                + body + "\n## Source provenance\n\n" + provenance, encoding="utf-8")
                records.append({"id": section_id, "title": title, "path": str(path.relative_to(target.parent)),
                                "source_location": url, "download_url": download_url,
                                "raw_path": str(raw_path.relative_to(target.parent)),
                                "sha256": hashlib.sha256(raw).hexdigest(),
                                "markdown_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                "characters": len(body), "interactive_resources": limitations})
                pending.update(link for link in links if link not in visited and allowed(link, collection))
            if len(visited) + len(pending) > 1200:
                raise ValueError(f"Unexpected crawl size for {collection['id']}; preserve previous snapshot")
            print(f"{collection['id']}: {len(records)} documents; {len(pending - visited)} discovered", flush=True)
    return {"id": collection["id"], "title": collection["title"], "publisher": collection["publisher"],
            "retrieved_at": retrieved_at, "source_urls": collection["seeds"], "content_version": version,
            "scope_prefixes": collection["prefixes"], "unavailable": unavailable,
            "sections": sorted(records, key=lambda record: record["id"])}


def validate_snapshot(knowledge: Path) -> list[str]:
    catalog_path = knowledge / "oficial" / "catalogo.json"
    if not catalog_path.exists():
        return []
    failures, seen = [], set()
    catalog = json.loads(catalog_path.read_text())
    source_catalog = knowledge / "catalogo.json"
    if source_catalog.exists():
        published = [item for item in json.loads(source_catalog.read_text())["books"] if item.get("format") == "web"]
        expected = [{**collection, "format": "web"} for collection in catalog["collections"]]
        if published != expected:
            failures.append("official collections are not synchronized with the MCP source catalog")
    for collection in catalog["collections"]:
        if not collection["sections"]:
            failures.append(f"empty official collection: {collection['id']}")
        for section in collection["sections"]:
            if section["id"] in seen:
                failures.append(f"duplicate official section: {section['id']}")
            seen.add(section["id"])
            for key, hash_key in (("path", "markdown_sha256"), ("raw_path", "sha256")):
                path = knowledge / section[key]
                if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != section[hash_key]:
                    failures.append(f"missing or changed official source: {section[key]}")
    return failures


def main():
    global CACHE_DIR
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--knowledge", type=Path, default=ROOT / "knowledge")
    parser.add_argument("--cache-dir", type=Path, help="Reuse downloads during retries of one snapshot import")
    args = parser.parse_args()
    CACHE_DIR = args.cache_dir
    if CACHE_DIR:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
    retrieved_at = datetime.now(timezone.utc).isoformat()
    args.knowledge.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".official-guides-", dir=args.knowledge.parent) as temporary:
        staged = Path(temporary) / "oficial"
        staged.mkdir()
        collections = [import_collection(collection, staged, retrieved_at, args.workers) for collection in COLLECTIONS]
        (staged / "catalogo.json").write_text(json.dumps({"retrieved_at": retrieved_at, "collections": collections},
                                                       ensure_ascii=False, indent=2) + "\n")
        lines = ["# Guías oficiales de diseño y accesibilidad", "", f"Snapshot UTC: {retrieved_at}", "",
                 "Texto fuente, sin traducción ni resumen. Las imágenes, videos y ejemplos interactivos quedan enlazados. "
                 "Las tablas dinámicas de Material se identifican como recursos pendientes de consultar en origen. "
                 "No se actualiza automáticamente; revisar la fuente oficial para decisiones dependientes de versión.", ""]
        for collection in collections:
            lines.extend([f"## {collection['title']}", "", f"MCP book_id: `{collection['id']}`", ""])
            for section in collection["sections"]:
                relative = Path(section["path"]).relative_to("oficial")
                lines.append(f"- [{section['title']}]({relative}) | [original]({section['source_location']}) | `{section['id']}`")
            for item in collection["unavailable"]:
                lines.append(f"- Unavailable: {item['url']} | {item['reason']}")
            lines.append("")
        (staged / "INDEX.md").write_text("\n".join(lines) + "\n")
        errors = validate_snapshot(staged.parent)
        if errors:
            raise ValueError("\n".join(errors))
        target, backup = args.knowledge / "oficial", Path(temporary) / "previous"
        if target.exists():
            os.replace(target, backup)
        try:
            os.replace(staged, target)
        except Exception:
            if backup.exists():
                os.replace(backup, target)
            raise
        integrate_official_catalog(args.knowledge)
        print(json.dumps({"collections": len(collections), "documents": sum(len(c['sections']) for c in collections)}))


if __name__ == "__main__":
    main()
