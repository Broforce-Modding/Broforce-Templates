import importlib.util
import io
import json
import os
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

from broforce_tools.project import Project
from broforce_tools.thunderstore import do_package
from conftest import make_mod

SCRIPT = Path(__file__).resolve().parents[2] / ".claude" / "skills" / "thunderstore-release" / "scripts" / "preview_package.py"

COMMUNITY_URL = "https://thunderstore.io/c/broforce/"
CATEGORIES_URL = "https://thunderstore.io/api/experimental/community/broforce/category/"
RENDER_URL = "https://thunderstore.io/api/experimental/frontend/render-markdown/"
STYLESHEET_URL = "https://thunderstore.io/assets/style-test.css"
BANNER_URL = "https://ccdn.thunderstore.io/assets/broforce/broforce-bg-1920x620.webp"
FONT_URL = "https://thunderstore.io/assets/Inter-Regular-test.woff2"
USER_AGENT = "thunderstore-release-preview/1.0"

COMMUNITY_PAGE = (
    '<!DOCTYPE html><html lang="en"><head>'
    "<style>@layer utils, cyberstorm, cyberstorm-theme, nimbus, nimbus-overrides;</style>"
    '<link rel="stylesheet" href="/assets/style-test.css"/></head><body>'
    '<div class="page community "><div class="community__header"><div class="community__background">'
    f'<div class="community__background-image"><img src="{BANNER_URL}" alt="Broforce"/></div></div>'
    '<a class="link community__upload-button fa-upload" href="/package/create/">Upload package</a></div>'
    '<div class="package-search"><div class="card-package">other packages</div></div></div></body></html>'
)

THUNDERSTORE_CLASSES = [
    "card-package", "card-package__author", "card-package__content", "card-package__description",
    "card-package__footer", "card-package__heading", "card-package__image-wrapper", "card-package__info",
    "card-package__link", "card-package__media", "card-package__meta", "card-package__prefix",
    "card-package__tags", "card-package__title", "card-package__updated", "community", "container", "display",
    "display--size--3", "display--variant--primary", "flex--y", "heading", "heading--size--3",
    "heading--variant--primary", "icon", "icon--inline", "icon--variant--accent", "image", "image--fullwidth",
    "image--issquare", "image--variant--primary", "image__content", "image__src", "island", "island-container",
    "layout__main", "link", "link-disabled", "markdown", "markdown-wrapper", "meta-item", "meta-item--size--12",
    "meta-item--variant--default", "package-listing__content", "package-listing__package-content-section",
    "package-search__grid", "page", "page-header", "page-header--detailed", "page-header__content-detailed",
    "page-header__description", "page-header__heading", "page-header__image", "page-header__info",
    "page-header__meta", "page-header__meta-item", "tabs", "tabs--variant--default", "tabs-item",
    "tabs-item--current", "tag", "tag--dark", "tag--hoverable", "tag--size--xsmall", "tag--variant--primary",
    "width-100", "community__header", "community__background", "community__background-image",
    "community__upload-button",
]

CATEGORIES = [
    {"name": "Audio", "slug": "audio"}, {"name": "Misc", "slug": "misc"}, {"name": "Libraries", "slug": "libraries"},
    {"name": "Tools", "slug": "tools"}, {"name": "Bros", "slug": "bros"}, {"name": "Modpacks", "slug": "modpacks"},
    {"name": "Mods", "slug": "mods"},
]


def stylesheet(classes=THUNDERSTORE_CLASSES, fonts=(FONT_URL,)):
    faces = "".join(f'@font-face{{font-family:Inter;src:url({url}) format("woff2")}}' for url in fonts)
    rules = "".join(f".{name}{{color:red}}" for name in classes)
    return f"{faces}@layer cyberstorm{{{rules}}}.home{{background:url(/cyberstorm-static/images/home.webp)}}"


class Response:
    def __init__(self, status, body):
        self.status = status
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeThunderstore:
    def __init__(self):
        self.community_page = COMMUNITY_PAGE
        self.css = stylesheet()
        self.categories = CATEGORIES
        self.render = lambda markdown: "<p>" + markdown.replace("<", "&lt;") + "</p>"
        self.refusals = {}
        self.images = {}
        self.unreachable = set()
        self.calls = []
        self.delay = 0
        self.active = 0
        self.most_active = 0
        self.lock = threading.Lock()

    def __call__(self, request, timeout=None):
        with self.lock:
            self.active += 1
            self.most_active = max(self.most_active, self.active)
            self.calls.append((request.get_method(), request.full_url, request.data, request.get_header("User-agent")))
        try:
            if self.delay:
                time.sleep(self.delay)
            url, method = request.full_url, request.get_method()
            if url in self.unreachable:
                raise urllib.error.URLError("Name or service not known")
            if url == RENDER_URL and method == "POST":
                markdown = json.loads(request.data.decode("utf-8"))["markdown"]
                if markdown in self.refusals:
                    return self.fail(url, 400, json.dumps({"markdown": [self.refusals[markdown]]}))
                return Response(200, json.dumps({"html": self.render(markdown)}).encode("utf-8"))
            if url == COMMUNITY_URL:
                return Response(200, self.community_page.encode("utf-8"))
            if url == STYLESHEET_URL:
                return Response(200, self.css.encode("utf-8"))
            if url == CATEGORIES_URL:
                return Response(200, json.dumps({"pagination": {"next_link": None}, "results": self.categories}).encode())
            if url == BANNER_URL or url.endswith(".woff2"):
                return Response(200, b"asset:" + url.encode())
            if url in self.images:
                status = self.images[url]
                status = status.get(method, 200) if isinstance(status, dict) else status
                return self.fail(url, status, "") if status >= 400 else Response(status, b"")
            raise urllib.error.URLError(f"no stub for {method} {url}")
        finally:
            with self.lock:
                self.active -= 1

    @staticmethod
    def fail(url, status, body):
        raise urllib.error.HTTPError(url, status, "error", {}, io.BytesIO(body.encode("utf-8")))

    def requests(self, method, url):
        return [call for call in self.calls if call[0] == method and call[1] == url]

    def rendered_markdown(self):
        return [json.loads(data.decode("utf-8"))["markdown"] for _, _, data, _ in self.requests("POST", RENDER_URL)]


@pytest.fixture
def preview():
    spec = importlib.util.spec_from_file_location("preview_package", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def site(monkeypatch):
    fake = FakeThunderstore()
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return fake


MANIFEST = {
    "name": "Test_Mod",
    "version_number": "1.2.0",
    "website_url": "https://github.com/someone/TestMod",
    "description": "Adds a test feature.",
    "dependencies": ["UMM-UMM-1.1.0", "RocketLib-RocketLib-2.4.3"],
    "author": "Alice",
}


@pytest.fixture
def release(tmp_path):
    folder = tmp_path / "Releases" / "Test Mod"
    folder.mkdir(parents=True)
    write_manifest(folder, MANIFEST)
    (folder / "icon.png").write_bytes(b"\x89PNG icon")
    (folder / "README.md").write_text("# Test Mod\n\nIt adds a test feature.\n", encoding="utf-8")
    (folder / "Changelog.md").write_text("## v1.2.0 (unreleased)\n- Added a test feature\n\n## v1.1.0\n- First\n",
                                         encoding="utf-8")
    return folder


def write_manifest(folder, manifest):
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def out(tmp_path):
    return tmp_path / "preview"


def run(preview, capsys, *argv):
    try:
        code = preview.main([str(arg) for arg in argv])
    except SystemExit as exit:
        code = exit.code
    captured = capsys.readouterr()
    return code, captured.out.splitlines(), captured.err


def page(out):
    return (out / "index.html").read_text(encoding="utf-8")


def test_builds_the_page_and_prints_its_path(preview, site, capsys, release, out):
    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert lines == [os.path.abspath(out / "index.html")]
    html = page(out)
    assert "Test Mod</a>" in html
    assert '<span class="page-header__description">Adds a test feature.</span>' in html
    assert "https://github.com/someone/TestMod</a>" in html
    assert "Required (2)" in html
    assert '<div class="markdown"><p># Test Mod' in html
    assert "<style>@layer utils, cyberstorm, cyberstorm-theme, nimbus, nimbus-overrides;</style>" in html
    assert (out / "icon.png").read_bytes() == b"\x89PNG icon"


def test_downloads_the_stylesheet_fonts_and_banner_for_reading_from_disk(preview, site, capsys, release, out):
    code, _, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    css = (out / "assets" / "style-test.css").read_text(encoding="utf-8")
    assert 'url("Inter-Regular-test.woff2")' in css
    assert 'url("https://thunderstore.io/cyberstorm-static/images/home.webp")' in css
    assert (out / "assets" / "Inter-Regular-test.woff2").read_bytes() == b"asset:" + FONT_URL.encode()
    assert (out / "assets" / "broforce-bg-1920x620.webp").exists()
    html = page(out)
    assert '<link rel="stylesheet" href="assets/style-test.css"/>' in html
    assert 'src="assets/broforce-bg-1920x620.webp"' in html
    assert 'href="https://thunderstore.io/package/create/"' in html


def test_every_request_names_the_script_as_its_user_agent(preview, site, capsys, release, out):
    run(preview, capsys, release, "--out", out, "--category", "Mods")

    assert site.calls
    assert {agent for _, _, _, agent in site.calls} == {USER_AGENT}


def test_shows_the_name_with_underscores_as_spaces(preview, site, capsys, release, out):
    run(preview, capsys, release, "--out", out)

    html = page(out)
    assert "Test_Mod" not in html
    assert 'title="Test Mod by Alice"' in html
    assert '<h1 class="display display--variant--primary display--size--3 page-header__heading">Test Mod</h1>' in html


def test_shows_the_card_at_both_grid_widths(preview, site, capsys, release, out):
    run(preview, capsys, release, "--out", out)

    html = page(out)
    assert html.count('<div class="card-package">') == 2
    assert ".preview-card-narrow { width: 160px; }" in html
    assert ".preview-card-wide { width: 269.5px; }" in html


def test_out_is_required(preview, site, capsys, release):
    code, _, err = run(preview, capsys, release)

    assert code == 2
    assert "--out" in err
    assert site.calls == []


def test_a_missing_release_folder_is_a_usage_error(preview, site, capsys, tmp_path, out):
    code, _, err = run(preview, capsys, tmp_path / "nowhere", "--out", out)

    assert code == 2
    assert "nowhere is not a folder" in err
    assert site.calls == []


@pytest.mark.parametrize("name", ["manifest.json", "icon.png", "README.md"])
def test_a_release_folder_missing_a_package_file_is_a_usage_error(preview, site, capsys, release, out, name):
    (release / name).unlink()

    code, _, err = run(preview, capsys, release, "--out", out)

    assert code == 2
    assert f"has no {name}" in err
    assert site.calls == []


def test_an_out_that_is_a_file_is_a_usage_error(preview, site, capsys, release, tmp_path):
    target = tmp_path / "file"
    target.write_text("x", encoding="utf-8")

    code, _, err = run(preview, capsys, release, "--out", target)

    assert code == 2
    assert "is not a folder" in err


def test_the_team_defaults_to_the_manifest_author(preview, site, capsys, release, out):
    run(preview, capsys, release, "--out", out)

    assert '<a title="Alice" class="link card-package__link" href="#">Alice</a>' in page(out)


def test_team_overrides_the_manifest_author(preview, site, capsys, release, out):
    run(preview, capsys, release, "--out", out, "--team", "Bob")

    html = page(out)
    assert 'title="Test Mod by Bob"' in html
    assert "Alice" not in html


def test_team_is_required_when_the_manifest_has_no_author(preview, site, capsys, release, out):
    write_manifest(release, {key: value for key, value in MANIFEST.items() if key != "author"})

    code, _, err = run(preview, capsys, release, "--out", out)

    assert code == 2
    assert "--team" in err
    assert site.calls == []


def test_categories_show_as_card_tags_in_thunderstores_order(preview, site, capsys, release, out):
    code, _, _ = run(preview, capsys, release, "--out", out, "--category", "Mods", "--category", "bros")

    assert code == 0
    html = page(out)
    assert html.count('<div class="card-package__tags">') == 2
    assert html.index("<span>Bros</span>") < html.index("<span>Mods</span>")


@pytest.mark.parametrize("flags", [["--category", "Mods", "Bros"], ["--category", "Mods", "--category", "Bros"]])
def test_categories_are_taken_after_one_flag_or_one_flag_each(preview, site, capsys, release, out, flags):
    code, _, _ = run(preview, capsys, release, "--out", out, *flags)

    assert code == 0
    html = page(out)
    assert html.count("<span>Bros</span>") == 2
    assert html.count("<span>Mods</span>") == 2


def test_an_unknown_category_is_a_usage_error(preview, site, capsys, release, out):
    code, _, err = run(preview, capsys, release, "--out", out, "--category", "Weapons")

    assert code == 2
    assert "Weapons" in err
    assert "Mods" in err
    assert site.requests("POST", RENDER_URL) == []


def test_no_category_shows_no_tag_row_and_fetches_no_category_list(preview, site, capsys, release, out):
    run(preview, capsys, release, "--out", out)

    assert "card-package__tags" not in page(out)
    assert site.requests("GET", CATEGORIES_URL) == []


def test_the_changelog_is_shown_without_unreleased(preview, site, capsys, release, out):
    run(preview, capsys, release, "--out", out)

    assert "## v1.2.0\n- Added a test feature\n\n## v1.1.0\n- First\n" in site.rendered_markdown()
    assert "unreleased" not in page(out)
    assert '<a aria-current="true" class="link tabs-item tabs-item--current" href="#">Changelog</a>' in page(out)


def test_the_changelog_is_stripped_as_bt_package_ships_it(preview, site, capsys, tmp_path, monkeypatch, out):
    repos = tmp_path / "repos"
    monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(tmp_path / "templates"))
    monkeypatch.setenv("BROFORCE_REPOS_PARENT", str(repos))
    changelog = ("## v1.3.0: (UNRELEASED)\n- a\n\n##v1.2.1(unreleased)\n- b\n\n## 1.2.0 \t(Unreleased)\n- c\n\n"
                 "### v1.1.0 (unreleased)\n- d\n\n## v1.0.1\n(unreleased)\n- e\n\n## v1.0 (unreleased)\n- f\n\n"
                 "## v0.9.0 ( unreleased )\n- g\n\n# v0.8.0 (unreleased)\n- h\n")
    releases = make_mod(repos / "TestRepo", "MyMod", changelog=changelog)
    packaged = do_package(Project(name="MyMod", repo="TestRepo", subdir="MyMod", repos_parent=str(repos)),
                          non_interactive=True, keep_unreleased=True)
    with zipfile.ZipFile(packaged.zip_path) as package:
        shipped = package.read("CHANGELOG.md").decode("utf-8").replace("\r\n", "\n")
    capsys.readouterr()

    code, _, _ = run(preview, capsys, releases, "--out", out)

    assert code == 0
    assert shipped == ("## v1.3.0:\n- a\n\n##v1.2.1\n- b\n\n## 1.2.0\n- c\n\n### v1.1.0\n- d\n\n## v1.0.1\n- e\n\n"
                       "## v1.0 (unreleased)\n- f\n\n## v0.9.0 ( unreleased )\n- g\n\n# v0.8.0 (unreleased)\n- h\n")
    assert shipped in site.rendered_markdown()


def test_an_upper_case_changelog_name_is_found(preview, site, capsys, release, out):
    (release / "Changelog.md").rename(release / "CHANGELOG.md")

    code, _, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert len(site.rendered_markdown()) == 2


def test_no_changelog_means_no_changelog_render_and_a_disabled_tab(preview, site, capsys, release, out):
    (release / "Changelog.md").unlink()

    code, _, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert site.rendered_markdown() == ["# Test Mod\n\nIt adds a test feature.\n"]
    html = page(out)
    assert "Changelog tab" not in html
    assert 'class="link link-disabled tabs-item" role="link" aria-disabled="true"' in html


def readme_with(release, text):
    (release / "README.md").write_text(text, encoding="utf-8")


def test_reports_relative_missing_and_non_https_images(preview, site, capsys, release, out):
    readme_with(release, "images")
    site.render = lambda markdown: (
        '<p><img src="Screenshots/a.png" alt="a"> <img alt="inline"> <img src="http://example.com/b.png" alt="b"></p>'
        if markdown == "images" else "<p>changelog</p>")

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert lines[:-1] == [
        'README.md: image "Screenshots/a.png" is relative; Thunderstore needs a full https URL',
        'README.md: image with alt "inline" has no src',
        'README.md: image "http://example.com/b.png" is not https',
    ]
    assert site.requests("HEAD", "http://example.com/b.png") == []


def test_reports_an_https_image_that_does_not_return_200(preview, site, capsys, release, out):
    missing = "https://raw.githubusercontent.com/someone/TestMod/master/unpushed.png"
    readme_with(release, "images")
    site.render = lambda markdown: f'<p><img src="{missing}" alt="x"></p>' if markdown == "images" else ""
    site.images[missing] = 404

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert lines[:-1] == [f'README.md: image "{missing}" returned HTTP 404']
    assert len(site.requests("HEAD", missing)) == 1
    assert len(site.requests("GET", missing)) == 1


def test_an_image_that_refuses_head_is_checked_with_get(preview, site, capsys, release, out):
    image = "https://example.com/no-head.png"
    readme_with(release, "images")
    site.render = lambda markdown: f'<p><img src="{image}" alt="x"></p>' if markdown == "images" else ""
    site.images[image] = {"HEAD": 405, "GET": 200}

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert lines == [os.path.abspath(out / "index.html")]
    assert len(site.requests("GET", image)) == 1


def test_an_image_answering_head_with_200_is_not_fetched_again(preview, site, capsys, release, out):
    image = "https://example.com/fine.png"
    readme_with(release, "images")
    site.render = lambda markdown: f'<p><img src="{image}"><img src="{image}"></p>' if markdown == "images" else ""
    site.images[image] = 200

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert len(lines) == 1
    assert len(site.requests("HEAD", image)) == 1
    assert site.requests("GET", image) == []


def test_reports_an_unreachable_image(preview, site, capsys, release, out):
    image = "https://nowhere.invalid/a.png"
    readme_with(release, "images")
    site.render = lambda markdown: f'<p><img src="{image}"></p>' if markdown == "images" else ""
    site.unreachable.add(image)

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert lines[:-1] == [f'README.md: image "{image}" could not be fetched: Name or service not known']


def test_reports_each_tag_the_render_escaped_to_text(preview, site, capsys, release, out):
    readme_with(release, '<iframe src="https://example.com"></iframe>\n\n<video src="v.mp4"></video>\n\n`<div>`\n')
    site.render = lambda markdown: (
        '&lt;iframe src="https://example.com"&gt;&lt;/iframe&gt;\n'
        '<p>&lt;video src="v.mp4"&gt;&lt;/video&gt;</p>\n<p><code>&lt;div&gt;</code></p>'
        if markdown.startswith("<iframe") else "")

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert lines[:-1] == [
        "README.md: <iframe> shows as text; Thunderstore doesn't allow the tag",
        "README.md: <video> shows as text; Thunderstore doesn't allow the tag",
    ]


def test_text_the_readme_wrote_escaped_is_not_reported(preview, site, capsys, release, out):
    readme_with(release, "Use &lt;b&gt; for bold.\n")
    site.render = lambda markdown: "<p>Use &lt;b&gt; for bold.</p>" if markdown.startswith("Use") else ""

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert len(lines) == 1


def test_checks_the_changelogs_images_too(preview, site, capsys, release, out):
    site.render = lambda markdown: '<p><img src="shot.png"></p>' if markdown.startswith("## v1.2.0") else "<p>x</p>"

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert lines[:-1] == ['Changelog.md: image "shot.png" is relative; Thunderstore needs a full https URL']


def test_a_class_the_stylesheet_lacks_is_reported_and_fails_the_run(preview, site, capsys, release, out):
    site.css = stylesheet([name for name in THUNDERSTORE_CLASSES if name != "card-package__title"])

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 1
    assert lines == ['stylesheet lacks class "card-package__title"', os.path.abspath(out / "index.html")]


def test_the_preview_scaffold_classes_are_not_checked(preview, site, capsys, release, out):
    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert 'class="preview-section"' in page(out)
    assert not any("preview-" in line for line in lines[:-1])


def test_a_class_in_an_escaped_tag_is_not_checked(preview, site, capsys, release, out):
    readme_with(release, '<center class="x">big</center>\n')
    site.render = lambda markdown: '&lt;center class="x"&gt;big&lt;/center&gt;\n' if markdown.startswith("<center") else ""

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert lines[:-1] == ["README.md: <center> shows as text; Thunderstore doesn't allow the tag"]
    assert '&lt;center class="x"&gt;big' in page(out)


def test_a_class_shown_in_a_code_block_is_not_checked(preview, site, capsys, release, out):
    readme_with(release, '<pre><code>&lt;div class="x"&gt;</code></pre>\n')
    site.render = lambda markdown: ('<pre><code>&lt;div class="x"&gt;</code></pre>\n'
                                    if markdown.startswith("<pre>") else "")

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert lines == [os.path.abspath(out / "index.html")]


def test_live_header_classes_the_stylesheet_lacks_are_left_out(preview, site, capsys, release, out):
    code, _, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert 'class="link community__upload-button"' in page(out)


def test_a_refused_render_is_reported_as_that_refusal(preview, site, capsys, release, out):
    readme_with(release, "")
    site.refusals[""] = "This field may not be blank."

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 1
    assert lines == ["README.md: Thunderstore refused to render it: This field may not be blank."]
    assert not (out / "index.html").exists()


def test_an_over_long_changelog_refusal_names_the_changelog(preview, site, capsys, release, out):
    long_text = "a" * 100_001
    (release / "Changelog.md").write_text(long_text, encoding="utf-8")
    site.refusals[long_text] = "Ensure this field has no more than 100000 characters."

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 1
    assert lines == ["Changelog.md: Thunderstore refused to render it: "
                     "Ensure this field has no more than 100000 characters."]


def test_a_failed_fetch_fails_the_run_naming_what_it_could_not_fetch(preview, site, capsys, release, out):
    site.unreachable.add(COMMUNITY_URL)

    code, lines, err = run(preview, capsys, release, "--out", out)

    assert code == 1
    assert lines == []
    assert f"could not fetch {COMMUNITY_URL}: Name or service not known" in err


def test_a_failed_category_fetch_fails_the_run(preview, site, capsys, release, out):
    site.unreachable.add(CATEGORIES_URL)

    code, _, err = run(preview, capsys, release, "--out", out, "--category", "Mods")

    assert code == 1
    assert CATEGORIES_URL in err


def test_a_render_server_error_is_a_failed_fetch(preview, site, capsys, release, out):
    site.render = lambda markdown: site.fail(RENDER_URL, 500, "")

    code, _, err = run(preview, capsys, release, "--out", out)

    assert code == 1
    assert "could not render README.md" in err
    assert "HTTP 500" in err


def test_files_are_read_and_written_as_utf8(preview, site, capsys, release, out):
    write_manifest(release, dict(MANIFEST, description="Ajoute un café ✓ 日本"))
    (release / "README.md").write_bytes("﻿# Café ✓\n".encode("utf-8"))
    (release / "Changelog.md").write_text("## v1.2.0\n- Fixed naïve 日本\n", encoding="utf-8")

    code, _, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert sorted(site.rendered_markdown()) == ["# Café ✓\n", "## v1.2.0\n- Fixed naïve 日本\n"]
    written = (out / "index.html").read_bytes().decode("utf-8")
    assert "Ajoute un café ✓ 日本" in written
    assert "# Café ✓" in written


def test_a_readme_that_is_not_utf8_is_a_usage_error(preview, site, capsys, release, out):
    (release / "README.md").write_bytes("# Café\n".encode("latin-1"))

    code, _, err = run(preview, capsys, release, "--out", out)

    assert code == 2
    assert "README.md is not UTF-8" in err


def test_fetches_run_concurrently_up_to_the_cap(preview, site, capsys, release, out):
    count = 2 * preview.MAX_FETCHES
    fonts = [f"https://thunderstore.io/assets/Font-{n}.woff2" for n in range(count)]
    images = [f"https://example.com/{n}.png" for n in range(count)]
    site.css = stylesheet(fonts=fonts)
    readme_with(release, "images")
    site.render = lambda markdown: "".join(f'<img src="{url}">' for url in images) if markdown == "images" else ""
    site.images.update({url: 200 for url in images})
    site.delay = 0.02

    code, _, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert site.most_active == preview.MAX_FETCHES


def test_braces_in_the_readme_show_as_written(preview, site, capsys, release, out):
    readme_with(release, "Set {Speed} to {}.\n")

    code, _, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert '<div class="markdown"><p>Set {Speed} to {}.' in page(out)


def test_assets_sharing_a_file_name_are_kept_apart(preview, site, capsys, release, out):
    first, second = "https://thunderstore.io/assets/a/Inter.woff2", "https://thunderstore.io/assets/b/Inter.woff2"
    site.css = stylesheet(fonts=[first, second])

    code, _, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert (out / "assets" / "Inter.woff2").read_bytes() == b"asset:" + first.encode()
    assert (out / "assets" / "2-Inter.woff2").read_bytes() == b"asset:" + second.encode()
    css = (out / "assets" / "style-test.css").read_text(encoding="utf-8")
    assert 'url("Inter.woff2")' in css and 'url("2-Inter.woff2")' in css


def test_reports_an_image_answering_with_a_status_other_than_200(preview, site, capsys, release, out):
    image = "https://example.com/empty.png"
    readme_with(release, "images")
    site.render = lambda markdown: f'<p><img src="{image}"></p>' if markdown == "images" else ""
    site.images[image] = 204

    code, lines, _ = run(preview, capsys, release, "--out", out)

    assert code == 0
    assert lines[:-1] == [f'README.md: image "{image}" returned HTTP 204']
