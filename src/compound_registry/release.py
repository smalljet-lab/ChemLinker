"""The ready-made releases on GitHub: what the installer and the update fetch,
so that no installation needs Node.js.

Two things come from the Releases page of the project:

* **The extension packages** (:func:`install_packages`). Every release has
  ``chemlinker-<version>-firefox.xpi`` and ``chemlinker-<version>-chrome.zip``,
  built by the release workflow for :data:`DEFAULT_ELN_ORIGIN`. The installer
  takes the packages of the program's own version: from
  ``extension/artifacts/release/`` when they were downloaded before, else from
  GitHub (and keeps them there). For another ELN address the package is
  rewritten (:func:`for_eln`): a build writes the address only into
  ``manifest.json`` (``host_permissions`` and the content scripts'
  ``matches``) and, as one string literal, into the bundles, so changing those
  places gives exactly what ``npm run package -- --eln-origin URL`` gives. Then
  the packages are put where a build puts them (``extension_paths``): the
  ``.xpi`` and ``extension/dist/`` for Firefox, ``chrome-extension/`` and the
  ``.zip`` for Chrome.
* **The program files** (:func:`update_program`), for a folder that is not a
  git checkout: the source archive of the newest release is unpacked over the
  project folder. Files that are not part of the program (``.venv``, the
  saved ELN address, the extension packages) are not in the archive and stay.
  Python modules of the old version that the new one no longer has are
  removed, so that nothing stale is imported.

Nothing here touches the registry. Downloads go to GitHub only, over https,
with a generic User-Agent; a package is checked (a zip with the right
manifest and version) before it is used or kept.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Callable, Mapping, Sequence

from .errors import RegistryError
from .setup_wizard import DEFAULT_ELN_ORIGIN, parse_eln_origin

__all__ = ["REPOSITORY", "RELEASES_PAGE", "DownloadError", "Fetch", "http_get", "parse_version",
           "package_name", "package_url", "check_package", "for_eln", "install_packages",
           "latest_version", "update_program"]

REPOSITORY = "smalljet-lab/ChemLinker"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases"
_LATEST_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
_USER_AGENT = "ChemLinker-installer"
_TIMEOUT_S = 60
#: A larger download is refused (the packages are about 1 MB, the program
#: archive a few MB).
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
#: Where downloaded packages are kept, as they came, inside the project folder.
STORE = Path("extension") / "artifacts" / "release"
_PACKAGE_NAMES = {"firefox": "chemlinker-{version}-firefox.xpi",
                  "chrome": "chemlinker-{version}-chrome.zip"}
_VERSION = re.compile(r"^\d+(\.\d+){1,3}$")

#: ``url -> bytes``; raises :class:`DownloadError`.
Fetch = Callable[[str], bytes]


class DownloadError(RegistryError):
    """A download failed. ``missing`` is true when GitHub answered "not
    found" (no such release or file), false for a connection problem."""

    code = "download_failed"

    def __init__(self, message: str, *, missing: bool = False):
        super().__init__(message)
        self.missing = missing


def http_get(url: str) -> bytes:
    """The body of ``url`` (https, GitHub only)."""
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as response:  # noqa: S310 - fixed https URLs
            data = response.read(MAX_DOWNLOAD_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise DownloadError(f"{url} does not exist (HTTP 404).", missing=True) from None
        raise DownloadError(f"{url} could not be downloaded (HTTP {exc.code}).") from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise DownloadError(f"{url} could not be downloaded ({reason}). Is this PC connected to "
                            "the internet?") from None
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise DownloadError(f"{url} is larger than expected; it was not used.")
    return data


def parse_version(text: str) -> tuple[int, ...]:
    """``"0.16.1"`` (or ``"v0.16.1"``) as ``(0, 16, 1)``."""
    value = (text or "").strip().removeprefix("v")
    if not _VERSION.match(value):
        raise RegistryError(f"{text!r} is not a version number.", code="invalid_argument")
    return tuple(int(part) for part in value.split("."))


# --------------------------------------------------------------------------- extension packages

def package_name(version: str, browser: str) -> str:
    return _PACKAGE_NAMES[browser].format(version=version)


def package_url(version: str, browser: str) -> str:
    return f"{RELEASES_PAGE}/download/v{version}/{package_name(version, browser)}"


def _bad_package(name: str, why: str) -> RegistryError:
    return RegistryError(f"{name} is not a usable extension package ({why}).",
                         code="package_invalid")


def _safe_member(name: str) -> PurePosixPath | None:
    """The relative path of a zip member, or None for a folder entry. Refuses
    absolute paths and ``..``."""
    if name.endswith("/"):
        return None
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
        raise ValueError(name)
    return path


def check_package(data: bytes, version: str, browser: str) -> None:
    """Raise ``package_invalid`` unless ``data`` is the ``browser`` package of
    ``version``."""
    name = package_name(version, browser)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for member in archive.namelist():
                _safe_member(member)
            manifest = json.loads(archive.read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, ValueError, UnicodeDecodeError):
        raise _bad_package(name, "not a zip file with a manifest.json") from None
    if not isinstance(manifest, dict) or manifest.get("version") != version:
        raise _bad_package(name, f"it is not version {version}")
    marker = "browser_specific_settings" if browser == "firefox" else "key"
    if marker not in manifest:
        raise _bad_package(name, f"it is not the {browser.title()} package")


def _match_pattern(origin: str) -> str:
    """``https://host[:port]`` -> ``https://host/*`` (match patterns carry no port)."""
    found = re.fullmatch(r"https://(\[[^\]]+\]|[^:/\[\]]+)(:\d+)?", origin)
    if not found:
        raise RegistryError(f"{origin!r} is not an ELN address.", code="invalid_argument")
    return f"https://{found.group(1)}/*"


def for_eln(data: bytes, origin: str, name: str = "the package") -> bytes:
    """The package ``data`` (built for :data:`DEFAULT_ELN_ORIGIN`) for the ELN
    at ``origin``: the same files with the address changed in the manifest
    and in the bundles. Raises ``package_invalid`` when the package does not
    name the default address in exactly the places a build writes it."""
    origin = parse_eln_origin(origin)
    if origin == DEFAULT_ELN_ORIGIN:
        return data
    old_pattern, new_pattern = _match_pattern(DEFAULT_ELN_ORIGIN), _match_pattern(origin)
    old_literal = json.dumps(DEFAULT_ELN_ORIGIN).encode()
    new_literal = json.dumps(origin).encode()
    old_host = DEFAULT_ELN_ORIGIN.removeprefix("https://").encode()
    out = io.BytesIO()
    literals = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as source, \
                zipfile.ZipFile(out, "w") as target:
            for info in source.infolist():
                body = source.read(info)
                if info.filename == "manifest.json":
                    manifest = json.loads(body)
                    scripts = manifest.get("content_scripts")
                    if manifest.get("host_permissions") != [old_pattern] \
                            or not isinstance(scripts, list) or not scripts \
                            or any(s.get("matches") != [old_pattern] for s in scripts):
                        raise _bad_package(name, f"its manifest does not name {old_pattern}")
                    manifest["host_permissions"] = [new_pattern]
                    for script in scripts:
                        script["matches"] = [new_pattern]
                    body = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()
                elif info.filename.endswith(".js"):
                    literals += body.count(old_literal)
                    body = body.replace(old_literal, new_literal)
                if old_host in body:
                    raise _bad_package(name, f"{info.filename} names the ELN address in a place "
                                             "that cannot be changed")
                target.writestr(info, body)
    except (zipfile.BadZipFile, KeyError, ValueError, UnicodeDecodeError):
        raise _bad_package(name, "not a zip file with a manifest.json") from None
    if literals == 0:
        raise _bad_package(name, "its scripts do not name the ELN address")
    return out.getvalue()


def _write_bytes(path: Path, data: bytes) -> None:
    """Write ``data`` via a temporary file + ``os.replace``."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    except OSError as exc:
        raise _not_written(path, exc) from None
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except OSError as exc:
        Path(tmp).unlink(missing_ok=True)
        raise _not_written(path, exc) from None
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _not_written(path: Path, exc: OSError) -> RegistryError:
    return RegistryError(f"{path} could not be written ({exc.strerror or exc}). If a program "
                         "has it open, close that program and try again.", code="storage_error")


def _unpack_into(folder: Path, data: bytes) -> None:
    """Make ``folder`` hold exactly the files of the zip ``data``. A folder
    that is there already is replaced only when it is empty or holds an
    extension (a manifest.json), never anything else."""
    if folder.exists() and any(folder.iterdir()) and not (folder / "manifest.json").is_file():
        raise RegistryError(f"{folder} holds files that are not an extension; it was left "
                            "alone. Move them elsewhere and run the installer again.",
                            code="storage_error")
    fresh = folder.with_name(folder.name + ".new")
    try:
        if fresh.exists():
            shutil.rmtree(fresh)
        fresh.mkdir(parents=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                member = _safe_member(info.filename)
                if member is None:
                    continue
                path = fresh.joinpath(*member.parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.read(info))
        if folder.exists():
            shutil.rmtree(folder)
        fresh.rename(folder)
    except OSError as exc:
        raise RegistryError(f"{folder} could not be replaced ({exc.strerror or exc}). Close "
                            "Firefox and Chrome and try again.", code="storage_error") from None


def install_packages(root: Path, version: str, browsers: Sequence[str], origin: str,
                     paths: Mapping[str, Path], *, fetch: Fetch = http_get,
                     say: Callable[[str], None] = print) -> None:
    """Put the ready-made extension of ``version`` for ``browsers`` where a
    build puts it (``paths``: ``setup_wizard.extension_paths``), for the ELN
    at ``origin``. A package already in ``extension/artifacts/release/`` is
    used; one that is missing (or damaged) is downloaded from the release
    first. Raises :class:`DownloadError` when a package cannot be had."""
    store = root / STORE
    for browser in browsers:
        name = package_name(version, browser)
        kept = store / name
        data: bytes | None = None
        if kept.is_file():
            try:
                data = kept.read_bytes()
                check_package(data, version, browser)
                say(f"==> Using {name} (downloaded before, in {store})")
            except (OSError, RegistryError):
                data = None
        if data is None:
            say(f"==> Downloading {name} from {RELEASES_PAGE}")
            data = fetch(package_url(version, browser))
            check_package(data, version, browser)
            _write_bytes(kept, data)
        adapted = for_eln(data, origin, name)
        _write_bytes(paths[f"{browser}_package"], adapted)
        _unpack_into(paths[f"{browser}_folder"], adapted)


# --------------------------------------------------------------------------- program files

def latest_version(fetch: Fetch = http_get) -> str:
    """The version of the newest release (its tag without the ``v``)."""
    try:
        answer = json.loads(fetch(_LATEST_API))
        tag = answer["tag_name"]
        parse_version(tag)
    except (ValueError, KeyError, TypeError, RegistryError) as exc:
        if isinstance(exc, DownloadError):
            raise
        raise DownloadError(f"{_LATEST_API} gave an answer that could not be understood.") \
            from None
    return str(tag).removeprefix("v")


def _archive_url(version: str) -> str:
    return f"https://github.com/{REPOSITORY}/archive/refs/tags/v{version}.zip"


def _program_files(data: bytes, version: str) -> dict[PurePosixPath, tuple[bytes, int]]:
    """The files of a source archive (``ChemLinker-<version>/...``), without
    the top folder: ``{path: (content, unix mode or 0)}``. Raises
    ``package_invalid`` unless it is the program of ``version``."""
    name = f"ChemLinker {version}"
    files: dict[PurePosixPath, tuple[bytes, int]] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                member = _safe_member(info.filename)
                if member is None or len(member.parts) < 2:
                    continue
                inner = PurePosixPath(*member.parts[1:])
                files[inner] = (archive.read(info), (info.external_attr >> 16) & 0o777)
    except (zipfile.BadZipFile, ValueError):
        raise _bad_package(name, "not a zip file of the project") from None
    init = files.get(PurePosixPath("src/compound_registry/__init__.py"))
    if init is None or PurePosixPath("pyproject.toml") not in files \
            or PurePosixPath("extension/package.json") not in files:
        raise _bad_package(name, "it does not hold the project")
    if f'__version__ = "{version}"'.encode() not in init[0]:
        raise _bad_package(name, f"it is not version {version}")
    return files


def update_program(root: Path, current: str, *, fetch: Fetch = http_get,
                   say: Callable[[str], None] = print, dry_run: bool = False) -> dict[str, object]:
    """Bring the program files in ``root`` (not a git checkout) to the newest
    release when it is newer than ``current``. Returns ``{"before", "after",
    "changed"}``."""
    if (root / ".git").exists():
        raise RegistryError(f"{root} is a git checkout: update it with git (update.ps1 / "
                            "update.sh do that).", code="invalid_argument")
    newest = latest_version(fetch)
    result: dict[str, object] = {"before": current, "after": current, "changed": False}
    if parse_version(newest) <= parse_version(current):
        say(f"The newest release is {newest}; this program ({current}) is up to date.")
        return result
    say(f"A new version is available: {current} -> {newest}")
    if dry_run:
        say(f"Dry run: would download {_archive_url(newest)} and unpack it over {root}.")
        return result
    say(f"==> Downloading version {newest} from {RELEASES_PAGE}")
    files = _program_files(fetch(_archive_url(newest)), newest)
    say(f"==> Unpacking it over {root}")
    for path, (content, mode) in files.items():
        target = root.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        if os.name != "nt" and mode:
            os.chmod(target, mode)
    package = root / "src" / "compound_registry"
    for old in package.rglob("*.py"):
        if PurePosixPath(old.relative_to(root).as_posix()) not in files:
            old.unlink()
    result.update(after=newest, changed=True)
    return result
