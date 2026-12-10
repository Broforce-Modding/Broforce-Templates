#!/usr/bin/env python3
"""Build a local preview of a Broforce package's Thunderstore card, page header, README and changelog."""

import argparse
import concurrent.futures
import html
import http.client
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request

SITE = "https://thunderstore.io"
COMMUNITY_URL = SITE + "/c/broforce/"
CATEGORIES_URL = SITE + "/api/experimental/community/broforce/category/"
RENDER_URL = SITE + "/api/experimental/frontend/render-markdown/"
# thunderstore.io answers Python's default User-Agent with 403
USER_AGENT = "thunderstore-release-preview/1.0"
MAX_FETCHES = 16
TIMEOUT = 15
CHANGELOG_NAMES = ("Changelog.md", "CHANGELOG.md")
UNRELEASED = re.compile(r"(##\s*v?\d+\.\d+\.\d+:?)\s*\(unreleased\)", re.IGNORECASE)
CSS_URL = re.compile(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)""")
TAG_NAME = re.compile(r"<([A-Za-z][A-Za-z0-9-]*)")
NETWORK_ERRORS = (urllib.error.URLError, http.client.HTTPException, OSError, ValueError)

ICONS = {
    "download": ("0 0 448 512", "M256 32c0-17.7-14.3-32-32-32s-32 14.3-32 32l0 210.7-41.4-41.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l96 96c12.5 12.5 32.8 12.5 45.3 0l96-96c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L256 242.7 256 32zM64 320c-35.3 0-64 28.7-64 64l0 32c0 35.3 28.7 64 64 64l320 0c35.3 0 64-28.7 64-64l0-32c0-35.3-28.7-64-64-64l-46.9 0-56.6 56.6c-31.2 31.2-81.9 31.2-113.1 0L110.9 320 64 320zm304 56a24 24 0 1 1 0 48 24 24 0 1 1 0-48z"),
    "thumbs-up": ("0 0 512 512", "M80 160c17.7 0 32 14.3 32 32l0 256c0 17.7-14.3 32-32 32l-48 0c-17.7 0-32-14.3-32-32L0 192c0-17.7 14.3-32 32-32l48 0zM270.6 16C297.9 16 320 38.1 320 65.4l0 4.2c0 6.8-1.3 13.6-3.8 19.9L288 160 448 160c26.5 0 48 21.5 48 48 0 19.7-11.9 36.6-28.9 44 17 7.4 28.9 24.3 28.9 44 0 23.4-16.8 42.9-39 47.1 4.4 7.3 7 15.8 7 24.9 0 22.2-15 40.8-35.4 46.3 2.2 5.5 3.4 11.5 3.4 17.7 0 26.5-21.5 48-48 48l-87.9 0c-36.3 0-71.6-12.4-99.9-35.1L184 435.2c-15.2-12.1-24-30.5-24-50l0-186.6c0-14.9 3.5-29.6 10.1-42.9L226.3 43.3C234.7 26.6 251.8 16 270.6 16z"),
    "clock-rotate-left": ("0 0 576 512", "M288 64c106 0 192 86 192 192S394 448 288 448c-65.2 0-122.9-32.5-157.6-82.3-10.1-14.5-30.1-18-44.6-7.9s-18 30.1-7.9 44.6C124.1 468.6 201 512 288 512 429.4 512 544 397.4 544 256S429.4 0 288 0C202.3 0 126.5 42.1 80 106.7L80 80c0-17.7-14.3-32-32-32S16 62.3 16 80l0 112c0 17.7 14.3 32 32 32l24.6 0c.5 0 1 0 1.5 0l86 0c17.7 0 32-14.3 32-32s-14.3-32-32-32l-38.3 0C154.9 102.6 217 64 288 64zm24 88c0-13.3-10.7-24-24-24s-24 10.7-24 24l0 104c0 6.4 2.5 12.5 7 17l72 72c9.4 9.4 24.6 9.4 33.9 0s9.4-24.6 0-33.9l-65-65 0-94.1z"),
    "users": ("0 0 640 512", "M320 16a104 104 0 1 1 0 208 104 104 0 1 1 0-208zM96 88a72 72 0 1 1 0 144 72 72 0 1 1 0-144zM0 416c0-70.7 57.3-128 128-128 12.8 0 25.2 1.9 36.9 5.4-32.9 36.8-52.9 85.4-52.9 138.6l0 16c0 11.4 2.4 22.2 6.7 32L32 480c-17.7 0-32-14.3-32-32l0-32zm521.3 64c4.3-9.8 6.7-20.6 6.7-32l0-16c0-53.2-20-101.8-52.9-138.6 11.7-3.5 24.1-5.4 36.9-5.4 70.7 0 128 57.3 128 128l0 32c0 17.7-14.3 32-32 32l-86.7 0zM472 160a72 72 0 1 1 144 0 72 72 0 1 1 -144 0zM160 432c0-88.4 71.6-160 160-160s160 71.6 160 160l0 16c0 17.7-14.3 32-32 32l-256 0c-17.7 0-32-14.3-32-32l0-16z"),
    "github": ("0 0 512 512", "M173.9 397.4c0 2-2.3 3.6-5.2 3.6-3.3 .3-5.6-1.3-5.6-3.6 0-2 2.3-3.6 5.2-3.6 3-.3 5.6 1.3 5.6 3.6zm-31.1-4.5c-.7 2 1.3 4.3 4.3 4.9 2.6 1 5.6 0 6.2-2s-1.3-4.3-4.3-5.2c-2.6-.7-5.5 .3-6.2 2.3zm44.2-1.7c-2.9 .7-4.9 2.6-4.6 4.9 .3 2 2.9 3.3 5.9 2.6 2.9-.7 4.9-2.6 4.6-4.6-.3-1.9-3-3.2-5.9-2.9zM252.8 8c-138.7 0-244.8 105.3-244.8 244 0 110.9 69.8 205.8 169.5 239.2 12.8 2.3 17.3-5.6 17.3-12.1 0-6.2-.3-40.4-.3-61.4 0 0-70 15-84.7-29.8 0 0-11.4-29.1-27.8-36.6 0 0-22.9-15.7 1.6-15.4 0 0 24.9 2 38.6 25.8 21.9 38.6 58.6 27.5 72.9 20.9 2.3-16 8.8-27.1 16-33.7-55.9-6.2-112.3-14.3-112.3-110.5 0-27.5 7.6-41.3 23.6-58.9-2.6-6.5-11.1-33.3 2.6-67.9 20.9-6.5 69 27 69 27 20-5.6 41.5-8.5 62.8-8.5s42.8 2.9 62.8 8.5c0 0 48.1-33.6 69-27 13.7 34.7 5.2 61.4 2.6 67.9 16 17.7 25.8 31.5 25.8 58.9 0 96.5-58.9 104.2-114.8 110.5 9.2 7.9 17 22.9 17 46.4 0 33.7-.3 75.4-.3 83.6 0 6.5 4.6 14.4 17.3 12.1 100-33.2 167.8-128.1 167.8-239 0-138.7-112.5-244-251.2-244zM105.2 352.9c-1.3 1-1 3.3 .7 5.2 1.6 1.6 3.9 2.3 5.2 1 1.3-1 1-3.3-.7-5.2-1.6-1.6-3.9-2.3-5.2-1zm-10.8-8.1c-.7 1.3 .3 2.9 2.3 3.9 1.6 1 3.6 .7 4.3-.7 .7-1.3-.3-2.9-2.3-3.9-2-.6-3.6-.3-4.3 .7zm32.4 35.6c-1.6 1.3-1 4.3 1.3 6.2 2.3 2.3 5.2 2.6 6.5 1 1.3-1.3 .7-4.3-1.3-6.2-2.2-2.3-5.2-2.6-6.5-1zm-11.4-14.7c-1.6 1-1.6 3.6 0 5.9s4.3 3.3 5.6 2.3c1.6-1.3 1.6-3.9 0-6.2-1.4-2.3-4-3.3-5.6-2z"),
    "arrow-up-right": ("0 0 384 512", "M384 96c0-17.7-14.3-32-32-32L128 64c-17.7 0-32 14.3-32 32s14.3 32 32 32L274.7 128 9.4 393.4c-12.5 12.5-12.5 32.8 0 45.3s32.8 12.5 45.3 0L320 173.3 320 320c0 17.7 14.3 32 32 32s32-14.3 32-32l0-224z"),
}

SCAFFOLD_STYLE = """
.preview-section { display: flex; flex-direction: column; gap: 1rem; margin-top: 2rem; }
.preview-row { display: flex; flex-wrap: wrap; gap: 2rem; align-items: flex-start; }
.preview-card { flex: none; }
.preview-card .package-search__grid { grid-template-columns: minmax(0, 1fr); }
.preview-card-narrow { width: 160px; }
.preview-card-wide { width: 269.5px; }
.preview-page { width: 1128px; max-width: 100%; }
.preview-caption { margin: 0 0 .5rem; color: var(--color-text-tertiary); font-size: var(--font-size-body-sm); }
"""


class UsageError(Exception):
    pass


class FetchError(Exception):
    pass


class RenderRefused(Exception):
    pass


def open_url(url, method="GET", data=None, content_type=None):
    request = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": USER_AGENT})
    if content_type:
        request.add_header("Content-Type", content_type)
    return urllib.request.urlopen(request, timeout=TIMEOUT)


def describe(error):
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTP {error.code}"
    if isinstance(error, urllib.error.URLError):
        return str(error.reason)
    return str(error) or type(error).__name__


def fetch(url):
    try:
        with open_url(url) as response:
            return response.read()
    except NETWORK_ERRORS as error:
        raise FetchError(f"could not fetch {url}: {describe(error)}") from error


def fetch_text(url):
    return fetch(url).decode("utf-8", errors="replace")


def render(name, text):
    body = json.dumps({"markdown": text}).encode("utf-8")
    try:
        with open_url(RENDER_URL, "POST", body, "application/json") as response:
            payload = response.read()
    except urllib.error.HTTPError as error:
        if error.code != 400:
            raise FetchError(f"could not render {name} at {RENDER_URL}: {describe(error)}") from error
        answer = error.read().decode("utf-8", errors="replace")
        try:
            messages = json.loads(answer).get("markdown")
        except (ValueError, AttributeError):
            messages = None
        if isinstance(messages, list) and messages:
            answer = " ".join(str(message) for message in messages)
        raise RenderRefused(f"{name}: Thunderstore refused to render it: {answer.strip() or 'HTTP 400'}") from error
    except NETWORK_ERRORS as error:
        raise FetchError(f"could not render {name} at {RENDER_URL}: {describe(error)}") from error
    try:
        return json.loads(payload.decode("utf-8"))["html"]
    except (ValueError, KeyError, TypeError) as error:
        raise FetchError(f"{RENDER_URL} answered {name} with no html") from error


def image_problem(url):
    try:
        with open_url(url, "HEAD") as response:
            if response.status == 200:
                return None
    except NETWORK_ERRORS:
        pass
    try:
        with open_url(url) as response:
            status = response.status
    except urllib.error.HTTPError as error:
        return f"returned HTTP {error.code}"
    except NETWORK_ERRORS as error:
        return f"could not be fetched: {describe(error)}"
    return None if status == 200 else f"returned HTTP {status}"


def asset_name(names, url):
    if url not in names:
        base = urllib.parse.unquote(os.path.basename(urllib.parse.urlsplit(url).path))
        base = re.sub(r"[^A-Za-z0-9._-]", "_", base) or "asset"
        name, count = base, 1
        while name in names.values():
            count += 1
            name = f"{count}-{base}"
        names[url] = name
    return names[url]


def read_text(path):
    try:
        with open(path, encoding="utf-8-sig") as file:
            return file.read()
    except UnicodeDecodeError as error:
        raise UsageError(f"{path} is not UTF-8 (byte {error.start}: {error.reason})") from error


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)


def svg(icon, classes="icon icon--inline"):
    view_box, path = ICONS[icon]
    return (f'<svg class="{classes}" role="img" viewBox="{view_box}" aria-hidden="true">'
            f'<path fill="currentColor" d="{path}"></path></svg>')


def tabs_markup(current, dependency_count, has_changelog):
    items = [("details", "Details"), ("required", f"Required ({dependency_count})"), ("wiki", "Wiki"),
             ("changelog", "Changelog"), ("versions", "Versions"), ("source", "Analysis")]
    links = []
    for key, label in items:
        if key == "changelog" and not has_changelog:
            links.append(f'<a class="link link-disabled tabs-item" role="link" aria-disabled="true" tabindex="-1">{label}</a>')
        elif key == current:
            links.append(f'<a aria-current="true" class="link tabs-item tabs-item--current" href="#">{label}</a>')
        else:
            links.append(f'<a aria-current="false" class="link tabs-item" href="#">{label}</a>')
    return '<div class="tabs tabs--variant--default">' + "".join(links) + "</div>"


def section(title, body):
    return (f'<section class="preview-section"><h2 class="heading heading--variant--primary heading--size--3">'
            f'{html.escape(title)}</h2><div class="preview-page">{body}</div></section>')


def tab_content(top, rendered):
    return (f'<section class="package-listing__package-content-section">{top}<div class="package-listing__content">'
            f'<div class="markdown-wrapper"><div class="markdown">{rendered}</div></div></div></section>')


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="preview_package.py", description=__doc__)
    parser.add_argument("release_folder", metavar="RELEASE_FOLDER",
                        help="folder holding manifest.json, icon.png, README.md and the changelog")
    parser.add_argument("--out", required=True, metavar="OUTPUT_DIR", help="folder to write index.html and its assets to")
    parser.add_argument("--team", help="Thunderstore team name (default: the manifest's author)")
    parser.add_argument("--category", action="extend", nargs="+", default=[], metavar="CATEGORY",
                        help="one or more Broforce categories to show on the card")
    args = parser.parse_args(argv)
    folder, out = args.release_folder, args.out
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=MAX_FETCHES)
    try:
        if not os.path.isdir(folder):
            raise UsageError(f"{folder} is not a folder")
        for name in ("manifest.json", "icon.png", "README.md"):
            if not os.path.isfile(os.path.join(folder, name)):
                raise UsageError(f"{folder} has no {name}")
        manifest_path = os.path.join(folder, "manifest.json")
        try:
            manifest = json.loads(read_text(manifest_path))
        except ValueError as error:
            raise UsageError(f"{manifest_path} is not valid JSON: {error}") from error
        if not isinstance(manifest, dict) or not isinstance(manifest.get("name"), str) or not manifest["name"]:
            raise UsageError(f"{manifest_path} has no name")
        readme = read_text(os.path.join(folder, "README.md"))
        changelog_name = next((n for n in CHANGELOG_NAMES if os.path.isfile(os.path.join(folder, n))), None)
        changelog = UNRELEASED.sub(r"\1", read_text(os.path.join(folder, changelog_name))) if changelog_name else None
        team = args.team or manifest.get("author")
        if not isinstance(team, str) or not team:
            raise UsageError("manifest.json has no author; pass --team")
        if os.path.exists(out) and not os.path.isdir(out):
            raise UsageError(f"{out} is not a folder")

        categories = []
        if args.category:
            available, url = [], CATEGORIES_URL
            while url:
                try:
                    listing = json.loads(fetch_text(url))
                    available += [{"name": c["name"], "slug": c["slug"]} for c in listing["results"]]
                    url = (listing.get("pagination") or {}).get("next_link")
                except (ValueError, KeyError, TypeError, AttributeError) as error:
                    raise FetchError(f"{url} answered with no category list") from error
            by_name = {c["name"].lower(): c for c in available}
            unknown = [name for name in args.category if name.lower() not in by_name]
            if unknown:
                known = ", ".join(c["name"] for c in by_name.values())
                raise UsageError(f"unknown category {', '.join(unknown)}; Broforce's categories are {known}")
            for name in args.category:
                if by_name[name.lower()] not in categories:
                    categories.append(by_name[name.lower()])
            categories.sort(key=lambda c: c["slug"])

        renders = [("README.md", readme, pool.submit(render, "README.md", readme))]
        if changelog is not None:
            renders.append((changelog_name, changelog, pool.submit(render, changelog_name, changelog)))
        community_fetch = pool.submit(fetch_text, COMMUNITY_URL)
        rendered, refusals = [], []
        for name, source, future in renders:
            try:
                rendered.append((name, source, future.result()))
            except RenderRefused as refusal:
                refusals.append(str(refusal))
        if refusals:
            print("\n".join(refusals))
            return 1
        checks = []
        for name, source, markup in rendered:
            checked = set()
            for image in re.findall(r"<img\b([^>]*)>", markup):
                src = re.search(r'\bsrc="([^"]*)"', image)
                src = html.unescape(src.group(1)) if src else ""
                if not src:
                    alt = re.search(r'\balt="([^"]*)"', image)
                    label = f' with alt "{html.unescape(alt.group(1))}"' if alt and alt.group(1) else ""
                    checks.append(f"{name}: image{label} has no src")
                    continue
                scheme = urllib.parse.urlsplit(src).scheme.lower()
                if not scheme:
                    checks.append(f'{name}: image "{src}" is relative; Thunderstore needs a full https URL')
                elif scheme != "https":
                    checks.append(f'{name}: image "{src}" is not https')
                elif src not in checked:
                    checked.add(src)
                    checks.append((f'{name}: image "{src}"', pool.submit(image_problem, src)))
            shown = re.sub(r"<(code|pre)\b.*?</\1>", "\n", markup, flags=re.S | re.I)
            shown = html.unescape(re.sub(r"<[^>]*>", "\n", shown))
            written = {tag.lower() for tag in TAG_NAME.findall(source)}
            escaped = []
            for tag in TAG_NAME.findall(shown):
                if tag.lower() in written and tag.lower() not in escaped:
                    escaped.append(tag.lower())
            checks += [f"{name}: <{tag}> shows as text; Thunderstore doesn't allow the tag" for tag in escaped]

        community_page = community_fetch.result()
        stylesheet_urls = []
        for link in re.findall(r"<link\b[^>]*>", community_page):
            href = re.search(r'\bhref="([^"]+)"', link)
            if href and re.search(r'\brel="(?:[^"]*\s)?stylesheet[\s"]', link):
                stylesheet_urls.append(urllib.parse.urljoin(COMMUNITY_URL, html.unescape(href.group(1))))
        if not stylesheet_urls:
            raise FetchError(f"{COMMUNITY_URL} links no stylesheet")
        layers = [layer for style in re.findall(r"<style\b[^>]*>(.*?)</style>", community_page, flags=re.S)
                  for layer in re.findall(r"@layer\s[^{};]+;", style)]
        start = re.search(r'<div\b[^>]*\bclass="(?:[^"]*\s)?community__header(?:\s[^"]*)?"', community_page)
        header = None
        if start:
            depth = 0
            for tag in re.finditer(r"<(/?)div\b[^>]*>", community_page[start.start():]):
                depth += -1 if tag.group(1) else 1
                if depth == 0:
                    header = community_page[start.start():start.start() + tag.end()]
                    break
        if header is None:
            raise FetchError(f"{COMMUNITY_URL} has no community header")

        names, stylesheets, downloads, known_classes = {}, [], [], set()
        for css_url, future in [(url, pool.submit(fetch_text, url)) for url in stylesheet_urls]:
            css = future.result()
            fonts = [urllib.parse.urljoin(css_url, target.strip())
                     for face in re.findall(r"@font-face\s*\{[^}]*\}", css)
                     for _, target in CSS_URL.findall(face) if not target.strip().startswith("data:")]
            downloads += [font for font in fonts if font not in downloads]
            localized, last = [], 0
            for match in CSS_URL.finditer(css):
                target = match.group(2).strip()
                if not target.startswith(("data:", "#")):
                    url = urllib.parse.urljoin(css_url, target)
                    localized += [css[last:match.start()], f'url("{asset_name(names, url) if url in fonts else url}")']
                    last = match.end()
            css = "".join(localized) + css[last:]
            bare = re.sub(r'/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', "", CSS_URL.sub("", css), flags=re.S)
            known_classes |= set(re.findall(r"\.(-?[_a-zA-Z][-_a-zA-Z0-9]*)", bare))
            stylesheets.append((asset_name(names, css_url), css))
        for src in set(re.findall(r'<img\b[^>]*?\bsrc="([^"]*)"', header)):
            url = urllib.parse.urljoin(COMMUNITY_URL, html.unescape(src))
            if url not in downloads:
                downloads.append(url)
            header = header.replace(f'src="{src}"', f'src="assets/{asset_name(names, url)}"')
        header = re.sub(r'\bhref="([^"]*)"', lambda m: 'href="%s"' % html.escape(
            urllib.parse.urljoin(COMMUNITY_URL, html.unescape(m.group(1)))), header)
        header = re.sub(r'\bclass="([^"]*)"', lambda m: 'class="%s"' % " ".join(
            c for c in m.group(1).split() if c in known_classes), header)
        download_fetches = [(url, pool.submit(fetch, url)) for url in downloads]

        os.makedirs(os.path.join(out, "assets"), exist_ok=True)
        for name, css in stylesheets:
            write_text(os.path.join(out, "assets", name), css)
        for url, future in download_fetches:
            with open(os.path.join(out, "assets", asset_name(names, url)), "wb") as file:
                file.write(future.result())
        shutil.copyfile(os.path.join(folder, "icon.png"), os.path.join(out, "icon.png"))
        findings = []
        for check in checks:
            if isinstance(check, str):
                findings.append(check)
            elif check[1].result():
                findings.append(f"{check[0]} {check[1].result()}")

        e = html.escape
        display = manifest["name"].replace("-", " ").replace("_", " ")
        description = manifest.get("description") or ""
        website_url = manifest.get("website_url") or ""
        dependency_count = len(manifest.get("dependencies") or [])
        has_changelog = changelog is not None
        tags = ""
        if categories:
            tags = '<div class="card-package__tags">' + "".join(
                '<a class="tag tag--variant--primary tag--size--xsmall tag--dark tag--hoverable" href="#">'
                f'<span>{e(c["name"])}</span></a>' for c in categories) + "</div>"
        card = (
            '<div class="package-search__grid"><div class="card-package">'
            f'<a tabindex="-1" title="{e(display)} by {e(team)}" class="link card-package__media" href="#">'
            '<div class="image image--variant--primary card-package__image-wrapper image--issquare">'
            '<div class="image__content image--fullwidth">'
            f'<img src="icon.png" alt="{e(display)} icon" class="image__src" width="256" height="256"/>'
            '</div></div></a>'
            '<div class="card-package__content"><div class="card-package__info"><div class="card-package__heading">'
            f'<a title="{e(display)}" class="link card-package__title" href="#">{e(display)}</a></div>'
            '<div class="card-package__author"><span class="card-package__prefix">by</span>'
            f'<a title="{e(team)}" class="link card-package__link" href="#">{e(team)}</a></div></div>'
            + (f'<p class="card-package__description">{e(description)}</p>' if description.strip() else "")
            + tags
            + '<div class="card-package__footer"><div class="card-package__meta">'
            f'<div class="meta-item meta-item--variant--default meta-item--size--12">{svg("download")}0</div>'
            f'<button class="meta-item meta-item--variant--default meta-item--size--12">{svg("thumbs-up")}0</button>'
            '</div><span class="card-package__updated" aria-label="Last Updated">'
            f'{svg("clock-rotate-left", "icon icon--inline icon--variant--accent")}<time> just now</time></span>'
            '</div></div></div></div>'
        )
        meta = f'<a class="link page-header__meta-item" href="#">{svg("users")}{e(team)}</a>'
        if website_url:
            host = (urllib.parse.urlsplit(website_url).hostname or "").lower()
            icon = "github" if host in ("github.com", "www.github.com") else "arrow-up-right"
            meta += f'<a href="{e(website_url)}" class="link page-header__meta-item">{svg(icon)}{e(website_url)}</a>'
        page_header = (
            '<header class="page-header page-header--detailed">'
            '<div class="image image--variant--primary page-header__image image--issquare">'
            '<div class="image__content image--fullwidth">'
            '<img src="icon.png" alt="" class="image__src" width="96" height="96"/></div></div>'
            '<div class="page-header__content-detailed"><div class="page-header__info">'
            f'<h1 class="display display--variant--primary display--size--3 page-header__heading">{e(display)}</h1>'
            + (f'<span class="page-header__description">{e(description)}</span>' if description else "")
            + f'</div><div class="page-header__meta">{meta}</div></div></header>'
        )
        sections = section("Package list card", (
            '<div class="preview-row">'
            f'<div class="preview-card preview-card-narrow"><p class="preview-caption">160 px, the narrow column</p>{card}</div>'
            f'<div class="preview-card preview-card-wide"><p class="preview-caption">270 px, a 1920×1080 screen</p>{card}</div>'
            '</div>'))
        sections += section("Package page", tab_content(
            page_header + tabs_markup("details", dependency_count, has_changelog), "<!--preview-0-->"))
        if has_changelog:
            sections += section("Changelog tab", tab_content(tabs_markup("changelog", dependency_count, True), "<!--preview-1-->"))
        head = "".join(f"<style>{layer}</style>\n" for layer in layers)
        head += "".join(f'<link rel="stylesheet" href="assets/{e(name)}"/>\n' for name, _ in stylesheets)
        scaffold = (
            '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8"/>\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1"/>\n'
            f"<title>{e(display)} · Thunderstore preview</title>\n{head}<style>{SCAFFOLD_STYLE}</style>\n"
            "</head>\n<body>\n"
            '<div class="island-container flex--y width-100">\n'
            '<main class="island layout__main" data-level="1" id="main-content">\n'
            '<div class="container" data-size="default">\n<div class="page community">\n'
            f"{header}\n{sections}\n</div>\n</div>\n</main>\n</div>\n</body>\n</html>\n"
        )
        index = os.path.join(out, "index.html")
        write_text(index, re.sub(r"<!--preview-(\d)-->", lambda m: rendered[int(m.group(1))][2], scaffold))

        used = {c for value in re.findall(r'\bclass="([^"]*)"', scaffold) for c in value.split()}
        missing = sorted(c for c in used if not c.startswith("preview-") and c not in known_classes)
        findings += [f'stylesheet lacks class "{name}"' for name in missing]
        for finding in findings:
            print(finding)
        print(os.path.abspath(index))
        return 1 if missing else 0
    except UsageError as error:
        print(f"{parser.prog}: error: {error}", file=sys.stderr)
        return 2
    except (FetchError, OSError) as error:
        print(f"{parser.prog}: error: {error}", file=sys.stderr)
        return 1
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


if __name__ == "__main__":
    sys.exit(main())
