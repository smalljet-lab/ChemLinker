"""The ready-made releases (release.py): the extension packages the installer
puts in place, set to another ELN address without Node.js, and the program
files the update unpacks. Nothing is downloaded: GitHub is a fake that serves
packages built here, shaped like the ones the release workflow builds."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from compound_registry import release, setup_wizard
from compound_registry.errors import RegistryError
from compound_registry.release import DownloadError
from compound_registry.setup_wizard import DEFAULT_ELN_ORIGIN

DEFAULT_PATTERN = f"{DEFAULT_ELN_ORIGIN}/*"


def zip_of(files: dict[str, bytes | str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return out.getvalue()


def fake_package(version: str, browser: str, origin: str = DEFAULT_ELN_ORIGIN) -> bytes:
    """A package like the release workflow's: the address in the manifest and,
    as a string literal, in the bundles (src/shared/site.ts)."""
    pattern = setup_wizard.parse_eln_origin(origin)
    pattern = release._match_pattern(pattern)
    manifest = {"manifest_version": 3, "name": "ChemLinker", "version": version,
                "host_permissions": [pattern],
                "content_scripts": [{"matches": [pattern], "js": ["content.js"]},
                                    {"matches": [pattern], "js": ["bridge.js"]}]}
    if browser == "firefox":
        manifest["browser_specific_settings"] = {"gecko": {"id": "compound-registry@registry.local"}}
    else:
        manifest["key"] = "MIIB-fake-key"
    script = f'var SITE_ORIGIN = true ? {json.dumps(origin)} : DEFAULT_SITE;\n'
    return zip_of({"manifest.json": json.dumps(manifest, indent=2),
                   "background.js": script, "content.js": script,
                   "capture.js": "var x = 1;\n", "icons/icon-48.png": b"\x89PNG\r\n\x1a\nfake"})


class GitHub:
    """Stands in for the Releases page: serves the packages of ``versions``,
    the newest release ``latest`` and its source archive."""

    def __init__(self, *versions: str, latest: str | None = None, offline: bool = False,
                 archive: bytes | None = None):
        self.versions = set(versions)
        self.latest = latest
        self.offline = offline
        self.archive = archive
        self.urls: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        if self.offline:
            raise DownloadError(f"{url} could not be downloaded (no connection). Is this PC "
                                "connected to the internet?")
        if url.endswith("/releases/latest"):
            if self.latest is None:
                raise DownloadError(f"{url} does not exist (HTTP 404).", missing=True)
            return json.dumps({"tag_name": f"v{self.latest}"}).encode()
        if "/archive/refs/tags/" in url and self.archive is not None:
            return self.archive
        for version in self.versions:
            for browser in ("firefox", "chrome"):
                if url == release.package_url(version, browser):
                    return fake_package(version, browser)
        raise DownloadError(f"{url} does not exist (HTTP 404).", missing=True)

    @property
    def downloads(self) -> list[str]:
        return [url.rsplit("/", 1)[1] for url in self.urls]


def read_zip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


# --------------------------------------------------------------------------- one package

def test_versions():
    assert release.parse_version("0.16.1") == (0, 16, 1)
    assert release.parse_version("v1.2") == (1, 2)
    assert release.parse_version("0.16.10") > release.parse_version("0.16.9")
    for bad in ("", "1", "1.x", "v", "1.2.3.4.5"):
        with pytest.raises(RegistryError):
            release.parse_version(bad)


def test_package_names_and_urls():
    assert release.package_name("1.2.3", "firefox") == "chemlinker-1.2.3-firefox.xpi"
    assert release.package_url("1.2.3", "chrome") == (
        "https://github.com/smalljet-lab/ChemLinker/releases/download/v1.2.3/"
        "chemlinker-1.2.3-chrome.zip")


def test_a_package_is_checked_before_it_is_used():
    release.check_package(fake_package("1.2.3", "firefox"), "1.2.3", "firefox")
    release.check_package(fake_package("1.2.3", "chrome"), "1.2.3", "chrome")
    for data, version, browser in [
        (fake_package("1.2.3", "firefox"), "1.2.4", "firefox"),     # another version
        (fake_package("1.2.3", "chrome"), "1.2.3", "firefox"),      # the other browser
        (b"<html>not found</html>", "1.2.3", "firefox"),
        (zip_of({"readme.txt": "x"}), "1.2.3", "firefox"),
        (zip_of({"manifest.json": "{", "a.js": ""}), "1.2.3", "firefox"),
        (zip_of({"manifest.json": json.dumps({"version": "1.2.3", "key": "k"}),
                 "../evil.js": ""}), "1.2.3", "chrome"),
    ]:
        with pytest.raises(RegistryError) as info:
            release.check_package(data, version, browser)
        assert info.value.code == "package_invalid"


def test_the_default_address_leaves_the_package_as_it_is():
    data = fake_package("1.2.3", "firefox")
    assert release.for_eln(data, DEFAULT_ELN_ORIGIN) == data


@pytest.mark.parametrize("origin, pattern", [
    ("https://eln.example.org", "https://eln.example.org/*"),
    ("https://ELN.example.org:8443/", "https://eln.example.org/*"),
    ("https://10.0.0.5:8443", "https://10.0.0.5/*"),
])
def test_another_address_is_set_where_a_build_would_write_it(origin, pattern):
    for browser in ("firefox", "chrome"):
        files = read_zip(release.for_eln(fake_package("1.2.3", browser), origin))
        built = read_zip(fake_package("1.2.3", browser, setup_wizard.parse_eln_origin(origin)))
        assert sorted(files) == sorted(built)
        manifest = json.loads(files["manifest.json"])
        assert manifest == json.loads(built["manifest.json"])
        assert manifest["host_permissions"] == [pattern]
        assert all(s["matches"] == [pattern] for s in manifest["content_scripts"])
        for name in ("background.js", "content.js", "capture.js", "icons/icon-48.png"):
            assert files[name] == built[name], name
        assert not any(b"chemie.unibas.ch" in body for body in files.values())


def test_a_package_that_names_the_address_elsewhere_is_refused():
    package = read_zip(fake_package("1.2.3", "firefox"))
    for name, body in [
        ("manifest.json", json.dumps({**json.loads(package["manifest.json"]),
                                      "host_permissions": [DEFAULT_PATTERN, "https://x.org/*"]})),
        ("background.js", f"var s = '{DEFAULT_ELN_ORIGIN}';".encode()),
        ("page.html", f"<a href='{DEFAULT_ELN_ORIGIN}/x'>".encode()),
    ]:
        files = dict(package, **{name: body})
        with pytest.raises(RegistryError) as info:
            release.for_eln(zip_of(files), "https://eln.example.org")
        assert info.value.code == "package_invalid"
    scripts_without_address = dict(package, **{"background.js": b"1", "content.js": b"2"})
    with pytest.raises(RegistryError):
        release.for_eln(zip_of(scripts_without_address), "https://eln.example.org")


# --------------------------------------------------------------------------- putting it in place

def project(tmp_path: Path, version: str = "1.2.3") -> Path:
    root = tmp_path / "project"
    (root / "extension").mkdir(parents=True)
    (root / "extension" / "package.json").write_text(json.dumps({"version": version}))
    return root


def test_packages_are_downloaded_once_and_put_where_a_build_puts_them(tmp_path):
    root = project(tmp_path)
    paths = setup_wizard.extension_paths(root)
    github = GitHub("1.2.3")
    lines: list[str] = []
    release.install_packages(root, "1.2.3", ["firefox", "chrome"], "https://eln.example.org",
                             paths, fetch=github, say=lines.append)
    assert github.downloads == ["chemlinker-1.2.3-firefox.xpi", "chemlinker-1.2.3-chrome.zip"]
    store = root / "extension" / "artifacts" / "release"
    assert (store / "chemlinker-1.2.3-firefox.xpi").read_bytes() == fake_package("1.2.3", "firefox")
    for browser in ("firefox", "chrome"):
        package = read_zip(paths[f"{browser}_package"].read_bytes())
        assert json.loads(package["manifest.json"])["host_permissions"] == ["https://eln.example.org/*"]
        folder = paths[f"{browser}_folder"]
        assert sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()) \
            == sorted(package)
        assert (folder / "background.js").read_bytes() == package["background.js"]

    again = GitHub("1.2.3")
    release.install_packages(root, "1.2.3", ["firefox", "chrome"], DEFAULT_ELN_ORIGIN, paths,
                             fetch=again, say=lines.append)
    assert again.urls == []                                   # present already: not downloaded
    assert paths["firefox_package"].read_bytes() == fake_package("1.2.3", "firefox")
    assert any("downloaded before" in line for line in lines)


def test_a_damaged_kept_package_is_downloaded_again(tmp_path):
    root = project(tmp_path)
    kept = root / release.STORE / "chemlinker-1.2.3-firefox.xpi"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"half a download")
    github = GitHub("1.2.3")
    release.install_packages(root, "1.2.3", ["firefox"], DEFAULT_ELN_ORIGIN,
                             setup_wizard.extension_paths(root), fetch=github, say=lambda _: None)
    assert github.downloads == ["chemlinker-1.2.3-firefox.xpi"]
    assert kept.read_bytes() == fake_package("1.2.3", "firefox")


def test_a_missing_release_or_no_connection_changes_nothing(tmp_path):
    root = project(tmp_path, "9.9.9")
    paths = setup_wizard.extension_paths(root)
    with pytest.raises(DownloadError) as info:
        release.install_packages(root, "9.9.9", ["firefox"], DEFAULT_ELN_ORIGIN, paths,
                                 fetch=GitHub("1.2.3"), say=lambda _: None)
    assert info.value.missing
    with pytest.raises(DownloadError) as info:
        release.install_packages(root, "9.9.9", ["firefox"], DEFAULT_ELN_ORIGIN, paths,
                                 fetch=GitHub(offline=True), say=lambda _: None)
    assert not info.value.missing and "internet" in info.value.message
    assert not (root / "extension" / "artifacts").exists() and not paths["firefox_folder"].exists()


def test_a_wrong_download_is_not_kept(tmp_path):
    root = project(tmp_path)
    with pytest.raises(RegistryError) as info:
        release.install_packages(root, "1.2.3", ["firefox"], DEFAULT_ELN_ORIGIN,
                                 setup_wizard.extension_paths(root),
                                 fetch=lambda url: b"<html>sign in</html>", say=lambda _: None)
    assert info.value.code == "package_invalid"
    assert not (root / release.STORE).exists()


def test_a_folder_that_is_not_an_extension_is_never_replaced(tmp_path):
    root = project(tmp_path)
    paths = setup_wizard.extension_paths(root)
    paths["chrome_folder"].mkdir()
    (paths["chrome_folder"] / "my-notes.txt").write_text("mine")
    with pytest.raises(RegistryError) as info:
        release.install_packages(root, "1.2.3", ["chrome"], DEFAULT_ELN_ORIGIN, paths,
                                 fetch=GitHub("1.2.3"), say=lambda _: None)
    assert info.value.code == "storage_error"
    assert (paths["chrome_folder"] / "my-notes.txt").read_text() == "mine"


def test_an_older_extension_folder_is_replaced_completely(tmp_path):
    root = project(tmp_path)
    paths = setup_wizard.extension_paths(root)
    paths["firefox_folder"].mkdir(parents=True)
    (paths["firefox_folder"] / "manifest.json").write_text("{}")
    (paths["firefox_folder"] / "old-bundle.js").write_text("old")
    release.install_packages(root, "1.2.3", ["firefox"], DEFAULT_ELN_ORIGIN, paths,
                             fetch=GitHub("1.2.3"), say=lambda _: None)
    assert not (paths["firefox_folder"] / "old-bundle.js").exists()
    assert (paths["firefox_folder"] / "content.js").is_file()


# --------------------------------------------------------------------------- program files

def source_archive(version: str, extra: dict[str, str] | None = None) -> bytes:
    top = f"ChemLinker-{version}"
    files = {f"{top}/pyproject.toml": "[project]\n",
             f"{top}/extension/package.json": json.dumps({"version": version}),
             f"{top}/src/compound_registry/__init__.py": f'__version__ = "{version}"\n',
             f"{top}/src/compound_registry/new_module.py": "x = 1\n",
             f"{top}/update.ps1": "Write-Host new\r\n"}
    for name, body in (extra or {}).items():
        files[f"{top}/{name}"] = body
    return zip_of(files)


def old_install(tmp_path: Path) -> Path:
    root = tmp_path / "installed"
    package = root / "src" / "compound_registry"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('__version__ = "1.0.0"\n')
    (package / "removed_module.py").write_text("gone = True\n")
    (package / "data.txt").write_text("not a module")
    (root / "extension").mkdir()
    (root / "extension" / "local.config.json").write_text('{"elnOrigin": "https://eln.example.org"}')
    (root / ".venv").mkdir()
    (root / ".venv" / "marker").write_text("env")
    return root


def test_the_newest_release_is_unpacked_over_the_folder(tmp_path):
    root = old_install(tmp_path)
    github = GitHub(latest="1.1.0", archive=source_archive("1.1.0"))
    lines: list[str] = []
    result = release.update_program(root, "1.0.0", fetch=github, say=lines.append)
    assert result == {"before": "1.0.0", "after": "1.1.0", "changed": True}
    assert github.urls[-1] == ("https://github.com/smalljet-lab/ChemLinker/archive/refs/tags/"
                               "v1.1.0.zip")
    package = root / "src" / "compound_registry"
    assert (package / "__init__.py").read_text() == '__version__ = "1.1.0"\n'
    assert (package / "new_module.py").is_file()
    assert not (package / "removed_module.py").exists()        # nothing stale is imported
    assert (package / "data.txt").is_file()                    # only modules are removed
    assert (root / "update.ps1").read_bytes() == b"Write-Host new\r\n"
    assert (root / "extension" / "local.config.json").is_file()
    assert (root / ".venv" / "marker").read_text() == "env"
    assert "1.0.0 -> 1.1.0" in "\n".join(lines)


def test_nothing_is_downloaded_when_the_program_is_up_to_date(tmp_path):
    root = old_install(tmp_path)
    for current in ("1.1.0", "1.2.0"):
        github = GitHub(latest="1.1.0", archive=source_archive("1.1.0"))
        lines: list[str] = []
        result = release.update_program(root, current, fetch=github, say=lines.append)
        assert result["changed"] is False and len(github.urls) == 1
        assert "up to date" in lines[0]
    assert (root / "src" / "compound_registry" / "removed_module.py").is_file()


def test_a_dry_run_only_says_what_it_would_do(tmp_path):
    root = old_install(tmp_path)
    github = GitHub(latest="1.1.0", archive=source_archive("1.1.0"))
    lines: list[str] = []
    assert release.update_program(root, "1.0.0", fetch=github, say=lines.append,
                                  dry_run=True)["changed"] is False
    assert len(github.urls) == 1 and "Dry run" in lines[-1]
    assert (root / "src" / "compound_registry" / "removed_module.py").is_file()


def test_a_git_checkout_or_a_wrong_archive_is_left_alone(tmp_path):
    root = old_install(tmp_path)
    (root / ".git").mkdir()
    with pytest.raises(RegistryError):
        release.update_program(root, "1.0.0", fetch=GitHub(latest="1.1.0"), say=lambda _: None)
    (root / ".git").rmdir()
    for archive in (source_archive("1.0.5"), zip_of({"ChemLinker-1.1.0/readme.md": "x"}),
                    zip_of({"ChemLinker-1.1.0/../../evil.py": "x"}), b"not a zip"):
        with pytest.raises(RegistryError) as info:
            release.update_program(root, "1.0.0", fetch=GitHub(latest="1.1.0", archive=archive),
                                   say=lambda _: None)
        assert info.value.code == "package_invalid"
    assert (root / "src" / "compound_registry" / "removed_module.py").is_file()
    assert not (tmp_path / "evil.py").exists()


def test_no_connection_changes_nothing(tmp_path):
    root = old_install(tmp_path)
    with pytest.raises(DownloadError):
        release.update_program(root, "1.0.0", fetch=GitHub(offline=True), say=lambda _: None)
    with pytest.raises(DownloadError):
        release.latest_version(lambda url: b"<html>")
    assert (root / "src" / "compound_registry" / "removed_module.py").is_file()
