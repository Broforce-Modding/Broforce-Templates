"""Tests for the community listing, package download and corpus cache in thunderstore.py."""
import http.client
import io
import json
import os
import time
import zipfile

import pytest

from broforce_tools import __version__, thunderstore
from broforce_tools.thunderstore import (
    CommunityListingUnavailable,
    PackageDownloadFailed,
    download_corpus,
    download_package,
    fetch_community_listing,
    fetch_thunderstore_version,
    get_corpus_dir,
    latest_version,
    load_community_listing,
)


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body


def serve(monkeypatch, body):
    """Answer every request with body, recording (url, User-Agent, timeout)."""
    requests = []

    def urlopen(request, timeout=None):
        requests.append((request.full_url, request.get_header("User-agent"), timeout))
        return FakeResponse(body)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    return requests


def serve_by_url(monkeypatch, bodies):
    """Answer each url from bodies; a url it lacks fails like a dead connection."""
    def urlopen(request, timeout=None):
        if request.full_url not in bodies:
            raise OSError("connection refused")
        return FakeResponse(bodies[request.full_url])

    monkeypatch.setattr("urllib.request.urlopen", urlopen)


def offline(monkeypatch, error=None):
    def urlopen(*args, **kwargs):
        raise error or OSError("network is unreachable")

    monkeypatch.setattr("urllib.request.urlopen", urlopen)


def zip_bytes(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in entries.items():
            archive.writestr(zipfile.ZipInfo(name), content)
    return buffer.getvalue()


def siblings(path):
    return sorted(os.listdir(os.path.dirname(path)))


def version_entry(number, active=True, dependencies=("UMM-UMM-1.1.0",), url=None):
    return {"version_number": number, "is_active": active, "dependencies": list(dependencies),
            "download_url": url or f"https://example.test/{number}"}


def listing_package(full_name, *versions, deprecated=False):
    return {"full_name": full_name, "is_deprecated": deprecated, "versions": list(versions)}


class TestGet:
    def test_every_request_names_bt_and_its_version(self, monkeypatch):
        requests = serve(monkeypatch, b"body")
        assert thunderstore._get("https://example.test/x", timeout=7) == b"body"
        assert requests == [("https://example.test/x", f"broforce-tools/{__version__}", 7)]

    def test_version_fetch_keeps_its_five_second_timeout(self, monkeypatch):
        requests = serve(monkeypatch, json.dumps({"latest": {"version_number": "2.4.3"}}).encode())
        assert fetch_thunderstore_version("RocketLib", "RocketLib") == "2.4.3"
        assert requests == [("https://thunderstore.io/api/experimental/package/RocketLib/RocketLib/",
                             f"broforce-tools/{__version__}", 5)]

    def test_version_fetch_gives_none_on_garbage(self, monkeypatch):
        serve(monkeypatch, b"not json")
        assert fetch_thunderstore_version("UMM", "UMM") is None


class TestFetchCommunityListing:
    def test_returns_the_listing_unfiltered(self, monkeypatch):
        packages = [listing_package("A-Gone", version_entry("1.0.0"), deprecated=True)]
        requests = serve(monkeypatch, json.dumps(packages).encode())
        assert fetch_community_listing() == packages
        assert requests[0][0] == "https://thunderstore.io/c/broforce/api/v1/package/"

    @pytest.mark.parametrize("error", [OSError("no route"), http.client.IncompleteRead(b"")])
    def test_a_failed_request_raises_the_named_exception(self, monkeypatch, error):
        offline(monkeypatch, error)
        with pytest.raises(CommunityListingUnavailable):
            fetch_community_listing()

    @pytest.mark.parametrize("body", [b"<html>", b"\xff\xfe", b'{"not": "a list"}'])
    def test_a_bad_body_raises_the_named_exception(self, monkeypatch, body):
        serve(monkeypatch, body)
        with pytest.raises(CommunityListingUnavailable):
            fetch_community_listing()

    def test_the_message_is_neutral_about_who_called(self, monkeypatch):
        offline(monkeypatch)
        with pytest.raises(CommunityListingUnavailable) as raised:
            fetch_community_listing()
        assert "--corpus" not in str(raised.value)


class TestLoadCommunityListing:
    def cache_file(self, cache_dir):
        return cache_dir / "community_listing.json"

    def test_a_fetch_rewrites_the_cache_with_no_age(self, monkeypatch, isolated_cache):
        self.cache_file(isolated_cache).write_text("[]", encoding="utf-8")
        packages = [listing_package("A-Mod", version_entry("1.0.0"))]
        serve(monkeypatch, json.dumps(packages).encode())
        assert load_community_listing() == (packages, None)
        assert json.loads(self.cache_file(isolated_cache).read_text(encoding="utf-8")) == packages
        assert not [f for f in os.listdir(isolated_cache) if f.endswith(".partial")]

    def test_the_cache_file_gets_the_mode_a_plain_write_gives(self, monkeypatch, isolated_cache, umask_022):
        serve(monkeypatch, b"[]")
        load_community_listing()
        assert self.cache_file(isolated_cache).stat().st_mode & 0o777 == 0o644

    def test_the_first_fetch_creates_the_cache_folder(self, monkeypatch, tmp_path):
        monkeypatch.setenv("BROFORCE_CACHE_DIR", str(tmp_path / "new" / "cache"))
        serve(monkeypatch, b"[]")
        assert load_community_listing() == ([], None)
        assert (tmp_path / "new" / "cache" / "community_listing.json").is_file()

    def test_a_cache_that_cant_be_written_still_returns_the_listing(self, monkeypatch):
        serve(monkeypatch, b"[]")

        def refuse(*args):
            raise PermissionError("read-only")

        monkeypatch.setattr(thunderstore, "_write_cached_listing", refuse)
        assert load_community_listing() == ([], None)

    def test_offline_returns_the_cached_copy_and_its_age(self, monkeypatch, isolated_cache):
        packages = [listing_package("A-Mod", version_entry("1.0.0"))]
        cache_file = self.cache_file(isolated_cache)
        cache_file.write_text(json.dumps(packages), encoding="utf-8")
        two_hours_ago = time.time() - 2 * 3600
        os.utime(cache_file, (two_hours_ago, two_hours_ago))
        offline(monkeypatch)
        listing, age = load_community_listing()
        assert listing == packages
        assert age == pytest.approx(2 * 3600, abs=60)

    def test_offline_with_no_cache_raises(self, monkeypatch):
        offline(monkeypatch)
        with pytest.raises(CommunityListingUnavailable):
            load_community_listing()

    def test_offline_with_a_corrupt_cache_raises(self, monkeypatch, isolated_cache):
        self.cache_file(isolated_cache).write_text("{half", encoding="utf-8")
        offline(monkeypatch)
        with pytest.raises(CommunityListingUnavailable):
            load_community_listing()


class TestLatestVersion:
    def test_picks_by_version_number_not_list_order(self):
        package = listing_package("A-Mod", version_entry("2.9.0"), version_entry("2.10.0"), version_entry("2.8.0"))
        assert latest_version(package)["version_number"] == "2.10.0"

    def test_skips_inactive_versions(self):
        package = listing_package("A-Mod", version_entry("2.0.0", active=False), version_entry("1.0.0"))
        assert latest_version(package)["version_number"] == "1.0.0"

    @pytest.mark.parametrize("versions", [[], [version_entry("1.0.0", active=False)]])
    def test_no_active_version_gives_none(self, versions):
        assert latest_version(listing_package("A-Mod", *versions)) is None

    def test_a_package_without_versions_gives_none(self):
        assert latest_version({"full_name": "A-Mod"}) is None


class TestDownloadPackage:
    def dest(self, tmp_path):
        return str(tmp_path / "A-Mod" / "1.0.0")

    def test_extracts_and_leaves_no_partial(self, monkeypatch, tmp_path):
        serve(monkeypatch, zip_bytes({"UMM/Mods/Mod/Mod.dll": b"dll", "manifest.json": b"{}"}))
        dest = self.dest(tmp_path)
        download_package("https://example.test/mod", dest)
        with open(os.path.join(dest, "UMM", "Mods", "Mod", "Mod.dll"), "rb") as f:
            assert f.read() == b"dll"
        assert siblings(dest) == ["1.0.0"]

    def test_the_folder_gets_the_mode_a_plain_mkdir_gives(self, monkeypatch, tmp_path, umask_022):
        serve(monkeypatch, zip_bytes({"manifest.json": b"{}"}))
        dest = self.dest(tmp_path)
        download_package("https://example.test/mod", dest)
        assert os.stat(dest).st_mode & 0o777 == 0o755

    def test_an_existing_folder_is_never_downloaded_again(self, monkeypatch, tmp_path):
        dest = self.dest(tmp_path)
        os.makedirs(dest)
        requests = serve(monkeypatch, b"")
        download_package("https://example.test/mod", dest)
        assert requests == []

    def test_backslash_entries_land_in_folders(self, monkeypatch, tmp_path):
        serve(monkeypatch, zip_bytes({"UMM\\Mods\\Mod\\Mod.dll": b"dll", "UMM\\Empty\\": b""}))
        dest = self.dest(tmp_path)
        download_package("https://example.test/mod", dest)
        assert os.path.isfile(os.path.join(dest, "UMM", "Mods", "Mod", "Mod.dll"))
        assert os.path.isdir(os.path.join(dest, "UMM", "Empty"))
        assert sorted(os.listdir(dest)) == ["UMM"]

    @pytest.mark.parametrize("entry", ["../escaped.dll", "..\\escaped.dll", "UMM/../../escaped.dll", "/tmp/escaped.dll"])
    def test_an_entry_that_escapes_is_refused(self, monkeypatch, tmp_path, entry):
        serve(monkeypatch, zip_bytes({"first.dll": b"ok", entry: b"bad"}))
        dest = self.dest(tmp_path)
        with pytest.raises(PackageDownloadFailed, match="escapes"):
            download_package("https://example.test/mod", dest)
        assert siblings(dest) == []
        assert not os.path.exists(tmp_path / "escaped.dll")

    def test_a_corrupt_zip_removes_the_sibling(self, monkeypatch, tmp_path):
        serve(monkeypatch, b"this is no zip")
        dest = self.dest(tmp_path)
        with pytest.raises(PackageDownloadFailed):
            download_package("https://example.test/mod", dest)
        assert siblings(dest) == []

    def test_a_failure_midway_through_extraction_removes_the_sibling(self, monkeypatch, tmp_path):
        data = bytearray(zip_bytes({"first.dll": b"good", "second.dll": b"damaged"}))
        data[data.index(b"damaged")] ^= 0xFF
        serve(monkeypatch, bytes(data))
        dest = self.dest(tmp_path)
        with pytest.raises(PackageDownloadFailed):
            download_package("https://example.test/mod", dest)
        assert siblings(dest) == []

    def test_a_failed_request_names_the_url(self, monkeypatch, tmp_path):
        offline(monkeypatch, http.client.IncompleteRead(b""))
        dest = self.dest(tmp_path)
        with pytest.raises(PackageDownloadFailed, match="https://example.test/mod"):
            download_package("https://example.test/mod", dest)
        assert siblings(dest) == []

    def test_another_run_finishing_first_counts_as_success(self, monkeypatch, tmp_path):
        dest = self.dest(tmp_path)
        real_extract = thunderstore._extract_package

        def extract_while_the_other_run_lands(data, partial):
            real_extract(data, partial)
            os.makedirs(os.path.join(dest, "theirs"))

        monkeypatch.setattr(thunderstore, "_extract_package", extract_while_the_other_run_lands)
        serve(monkeypatch, zip_bytes({"mine.dll": b"dll"}))
        download_package("https://example.test/mod", dest)
        assert os.listdir(dest) == ["theirs"]
        assert siblings(dest) == ["1.0.0"]


class FakeClock:
    """time's monotonic and sleep, with sleep advancing the clock instead of waiting."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class TestDownloadPackageRetry:
    @pytest.fixture
    def clock(self, monkeypatch):
        clock = FakeClock()
        monkeypatch.setattr(thunderstore, "time", clock)
        return clock

    @staticmethod
    def refusing_rename(monkeypatch, refusals):
        """os.rename raising PermissionError refusals times, then renaming; returns the errors it raised."""
        real = os.rename
        raised = []

        def rename(src, dst):
            if len(raised) < refusals:
                raised.append(PermissionError(13, "Access is denied", str(src)))
                raise raised[-1]
            real(src, dst)

        monkeypatch.setattr(os, "rename", rename)
        return raised

    @staticmethod
    def platform(monkeypatch, tmp_path, name):
        monkeypatch.setattr(thunderstore, "is_windows", lambda: name == "windows")
        proc_version = tmp_path / "proc_version"
        proc_version.write_text("Linux version 6.6.87.2-microsoft-standard-WSL2\n" if name == "wsl"
                                else "Linux version 6.18.59 (nixbld@localhost)\n")
        monkeypatch.setattr("broforce_tools.paths.PROC_VERSION", str(proc_version))

    def download(self, monkeypatch, tmp_path):
        serve(monkeypatch, zip_bytes({"Mod.dll": b"dll"}))
        dest = str(tmp_path / "A-Mod" / "1.0.0")
        download_package("https://example.test/mod", dest)
        return dest

    @pytest.mark.parametrize("name", ["windows", "wsl"])
    def test_a_refused_rename_is_retried_until_it_succeeds(self, name, clock, monkeypatch, tmp_path):
        self.platform(monkeypatch, tmp_path, name)
        raised = self.refusing_rename(monkeypatch, 3)
        dest = self.download(monkeypatch, tmp_path)
        assert len(raised) == 3
        assert clock.sleeps == [0.01] * 3
        with open(os.path.join(dest, "Mod.dll"), "rb") as f:
            assert f.read() == b"dll"
        assert siblings(dest) == ["1.0.0"]

    @pytest.mark.parametrize("name", ["windows", "wsl"])
    def test_a_rename_refused_past_the_bound_raises_the_last_error(self, name, clock, monkeypatch, tmp_path):
        self.platform(monkeypatch, tmp_path, name)
        raised = self.refusing_rename(monkeypatch, 10_000)
        with pytest.raises(PackageDownloadFailed) as error:
            self.download(monkeypatch, tmp_path)
        assert error.value.__cause__ is raised[-1]
        assert len(raised) > 1
        assert clock.now <= 1 < clock.now + 0.01
        assert siblings(str(tmp_path / "A-Mod" / "1.0.0")) == []

    def test_elsewhere_a_refused_rename_raises_at_once(self, clock, monkeypatch, tmp_path):
        self.platform(monkeypatch, tmp_path, "linux")
        raised = self.refusing_rename(monkeypatch, 1)
        with pytest.raises(PackageDownloadFailed) as error:
            self.download(monkeypatch, tmp_path)
        assert error.value.__cause__ is raised[0]
        assert len(raised) == 1 and clock.sleeps == []
        assert siblings(str(tmp_path / "A-Mod" / "1.0.0")) == []


class TestDownloadCorpus:
    def serve_packages(self, monkeypatch, *names):
        serve_by_url(monkeypatch, {f"https://example.test/{name}": zip_bytes({"Mod.dll": name.encode()}) for name in names})

    def cached(self):
        corpus = get_corpus_dir()
        return sorted(f"{package}/{version}" for package in os.listdir(corpus)
                      for version in os.listdir(os.path.join(corpus, package)))

    def test_takes_the_latest_active_version_of_packages_with_dependencies(self, monkeypatch):
        self.serve_packages(monkeypatch, "2.0.0", "1.1.0")
        listing = [
            listing_package("A-Mod", version_entry("3.0.0", active=False), version_entry("2.0.0"), version_entry("1.0.0")),
            listing_package("UMM-UMM", version_entry("1.1.0", dependencies=())),
            listing_package("ebkr-r2modman", version_entry("3.2.21", dependencies=())),
        ]
        assert download_corpus(listing) == {}
        assert self.cached() == ["A-Mod/2.0.0", "UMM-UMM/1.1.0"]

    def test_whether_a_package_qualifies_is_read_from_its_latest_version(self, monkeypatch):
        self.serve_packages(monkeypatch)
        listing = [listing_package("A-Dropped", version_entry("2.0.0", dependencies=()), version_entry("1.0.0"))]
        assert download_corpus(listing) == {}
        assert not os.path.exists(os.path.join(get_corpus_dir(), "A-Dropped"))

    def test_deprecated_packages_stay_in_the_corpus(self, monkeypatch):
        self.serve_packages(monkeypatch, "1.0.0")
        assert download_corpus([listing_package("A-Old", version_entry("1.0.0"), deprecated=True)]) == {}
        assert self.cached() == ["A-Old/1.0.0"]

    def test_prunes_older_versions_and_packages_no_longer_selected(self, monkeypatch):
        self.serve_packages(monkeypatch, "2.0.0")
        corpus = get_corpus_dir()
        os.makedirs(os.path.join(corpus, "A-Mod", "1.0.0"))
        os.makedirs(os.path.join(corpus, "A-Removed", "1.0.0"))
        download_corpus([listing_package("A-Mod", version_entry("2.0.0"))])
        assert self.cached() == ["A-Mod/2.0.0"]

    def test_a_cached_version_needs_no_network(self, monkeypatch):
        self.serve_packages(monkeypatch)
        os.makedirs(os.path.join(get_corpus_dir(), "A-Mod", "1.0.0"))
        assert download_corpus([listing_package("A-Mod", version_entry("1.0.0"))]) == {}

    def test_a_failed_package_is_returned_and_the_rest_still_arrive(self, monkeypatch):
        self.serve_packages(monkeypatch, "2.0.0")
        corpus = get_corpus_dir()
        os.makedirs(os.path.join(corpus, "A-Broken", "1.0.0"))
        failures = download_corpus([
            listing_package("A-Broken", version_entry("9.0.0")),
            listing_package("A-Mod", version_entry("2.0.0")),
        ])
        assert list(failures) == ["A-Broken"]
        assert "9.0.0" in failures["A-Broken"]
        assert self.cached() == ["A-Mod/2.0.0"]
