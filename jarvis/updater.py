"""In-place updates for the frozen JARVIS build.

The app checks a JSON manifest at ``JARVIS_UPDATE_URL``:

    {
      "version": "2.1",
      "url":     "https://.../JARVIS.exe",
      "sha256":  "<hex digest of that file>",
      "notes":   "What changed in this release"
    }

Any static host works — GitHub Releases, S3, a plain web server.

Swapping a running EXE: Windows refuses to delete a running executable but
allows renaming it. So the live EXE is renamed aside, the new one moved into
its place, and the fresh copy relaunched. The leftover is deleted on next
start. If anything fails midway the original name is restored.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

from . import net
from dataclasses import dataclass
from pathlib import Path

from .config import IS_MACOS, IS_WINDOWS, get_base_dir, get_setting

USER_AGENT = "JARVIS-Updater"
CONNECT_TIMEOUT = 20
OLD_SUFFIX = ".old.exe"
# macOS ships a zipped .app, Windows a bare executable.
DOWNLOAD_NAME = "JARVIS-update.zip" if sys.platform == "darwin" else "JARVIS.new.exe"


def platform_key() -> str:
    """Which build this machine needs.

    A Mac must not be handed JARVIS.exe, and an Apple Silicon Mac must not be
    handed an Intel build, so the manifest carries one entry per target.
    """
    if IS_WINDOWS:
        return "windows"
    if IS_MACOS:
        import platform

        return "macos-arm64" if platform.machine() == "arm64" else "macos-x86_64"
    return "linux"


def _entry_for_platform(data: dict) -> tuple[str, str]:
    """(url, sha256) for this machine, falling back to the flat manifest.

    Older manifests only describe the Windows build at the top level, and
    releases already in the wild look like that — so keep reading them.
    """
    platforms = data.get("platforms")
    if isinstance(platforms, dict):
        entry = platforms.get(platform_key())
        if isinstance(entry, dict):
            return (
                str(entry.get("url", "")).strip(),
                str(entry.get("sha256", "")).strip().lower(),
            )

    # No entry for this machine. The flat top-level fields describe the Windows
    # build — every release published so far looks like that — so anything but
    # Windows must decline rather than download an executable it cannot run.
    if not IS_WINDOWS:
        return "", ""
    return (
        str(data.get("url", "")).strip(),
        str(data.get("sha256", "")).strip().lower(),
    )


class UpdateError(RuntimeError):
    pass


@dataclass
class UpdateInfo:
    version: str
    url: str
    sha256: str
    notes: str = ""


def current_version() -> str:
    from . import __version__

    return __version__


# Where every copy looks unless .env says otherwise; "off" switches checks
# off. Until 10.0.2 there was no default, and the installer wrote
# JARVIS_UPDATE_URL from its own environment, which is empty on every PC but
# the developer's: a copy put on with JARVIS-Setup.exe never saw an update.
DEFAULT_UPDATE_URL = "https://github.com/jarvissystem20324/jarvis/releases/latest/download/update.json"


def get_update_url() -> str:
    value = get_setting("JARVIS_UPDATE_URL", DEFAULT_UPDATE_URL)
    return "" if value.lower() in {"off", "none", "no", "false", "0"} else value


# 13.4.2: the preview channel. A big bundle goes to people who chose
# "Get previews" (Settings → Updates) before it goes to everyone, which is what
# would have caught the untested "12.0.1". Previews are published under the
# fixed GitHub tag "preview" (a pre-release, so /latest never points at it).
PREVIEW_UPDATE_URL = "https://github.com/jarvissystem20324/jarvis/releases/download/preview/update.json"
CHANNEL_SETTING = "JARVIS_UPDATE_CHANNEL"


def channel() -> str:
    """'preview' or 'stable'."""
    return "preview" if get_setting(CHANNEL_SETTING, "stable").strip().lower() in {"preview", "beta", "on"} \
        else "stable"


def preview_url() -> str:
    return get_setting("JARVIS_PREVIEW_URL", PREVIEW_UPDATE_URL)


def parse_version(text: str) -> tuple[int, ...]:
    """'2.10.1' -> (2, 10, 1). Unparseable pieces sort as 0.

    A preview's number counts after the version it belongs to: '15.4.21q1' ->
    (15, 4, 21, 1). Run together it read as 15.4.211, newer than 15.4.22.
    """
    parts = []
    for chunk in str(text).strip().lstrip("vV").split("."):
        parts += [int(n) for n in re.findall(r"[0-9]+", chunk)] or [0]
    return tuple(parts) or (0,)


def is_newer(candidate: str, current: str) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    length = max(len(a), len(b))
    return a + (0,) * (length - len(a)) > b + (0,) * (length - len(b))


def _require_https(url: str, what: str) -> None:
    if url.lower().startswith("https://"):
        return

    # Point at the actual mistake. Truncating the value made a typo look like
    # a working https link being refused for no reason: a .env reading
    # "JARVIS_UPDATE_URL=update https://github.com/..." got cut at 60
    # characters, so the message read "must use https (refusing
    # https://github.com/...)" — which is nonsense from the user's side.
    marker = url.lower().find("https://")
    if marker > 0:
        junk = url[:marker]
        raise UpdateError(
            f"{what} has extra text before the address.\n\n"
            f"Remove {junk.strip()!r} from the start of the line, leaving:\n"
            f"  {url[marker:]}"
        )
    if url.lower().startswith("http://"):
        raise UpdateError(
            f"{what} uses http, which can be tampered with in transit. "
            f"Change it to https:\n  {'https://' + url[7:]}"
        )
    raise UpdateError(
        f"{what} must be a full https address.\n\nGot: {url[:120]!r}"
    )


def _uncached(url: str) -> str:
    """Add a unique query parameter so no cache can answer this.

    GitHub serves `/releases/latest/download/` through a CDN, and a manifest
    that has just been replaced keeps being served from cache for a while.
    Stale *notes* would only be untidy; a stale **version number** tells
    everyone they are already up to date and silently withholds the update —
    which is precisely the "it says latest version and doesn't update" report
    this project has already had once.

    Only the manifest is fetched this way. The download itself is checked
    against the SHA-256 in the manifest, so a cached copy of the binary is
    either correct or rejected.
    """
    import time

    separator = "&" if "?" in url else "?"
    return f"{url}{separator}_={int(time.time())}"


def check_for_update(url: str | None = None) -> UpdateInfo | None:
    """Return an UpdateInfo if the manifest advertises a newer version.

    On the preview channel both manifests are read and the newer offer wins:
    a preview user still gets a stable fix that is newer than the last preview.
    """
    if url is None and channel() == "preview" and get_update_url():
        stable_error = None
        try:
            stable = _check_manifest(get_update_url())
        except UpdateError as exc:
            stable, stable_error = None, exc
        try:
            preview = _check_manifest(preview_url())
        except UpdateError:
            preview = None   # no preview published right now is normal
        offers = [info for info in (stable, preview) if info is not None]
        if not offers:
            if stable_error is not None:
                raise stable_error
            return None
        return max(offers, key=lambda info: parse_version(info.version))
    return _check_manifest(url)


def _check_manifest(url: str | None = None) -> UpdateInfo | None:
    manifest_url = (url or get_update_url()).strip()
    if not manifest_url:
        raise UpdateError(
            "No update source configured. Set JARVIS_UPDATE_URL in your .env "
            "to the address of your update manifest."
        )
    _require_https(manifest_url, "Update URL")

    try:
        with net.urlopen(
            net.request(_uncached(manifest_url), {
                "User-Agent": USER_AGENT,
                # Belt and braces: the query string defeats the CDN, these
                # defeat any proxy in between.
                "Cache-Control": "no-cache, max-age=0",
                "Pragma": "no-cache",
            }),
            timeout=CONNECT_TIMEOUT,
        ) as response:
            raw = response.read(256 * 1024)
    except urllib.error.HTTPError as exc:
        raise UpdateError(f"Update server returned HTTP {exc.code}.") from None
    except (urllib.error.URLError, OSError) as exc:
        explanation = net.describe_ssl_error(exc)
        if explanation:
            raise UpdateError(explanation) from None
        raise UpdateError(f"Could not reach the update server: {exc}") from None

    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise UpdateError("The update manifest is not valid JSON.") from None

    version = str(data.get("version", "")).strip()
    download, digest = _entry_for_platform(data)

    if version and not download:
        raise UpdateError(
            f"Version {version} is available, but this release has no build "
            f"for {platform_key()}."
        )
    if not version or not download:
        raise UpdateError("The update manifest is missing 'version' or 'url'.")
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        # Without a digest we cannot tell a real build from a tampered one.
        raise UpdateError("The update manifest has no valid sha256 checksum.")
    _require_https(download, "Download URL")

    if not is_newer(version, current_version()):
        return None
    return UpdateInfo(version, download, digest, str(data.get("notes", "")).strip())


def download_update(info: UpdateInfo, progress=None) -> Path:
    """Download to a staging file and verify its checksum before returning."""
    target = get_base_dir() / DOWNLOAD_NAME
    digest = hashlib.sha256()

    try:
        with net.urlopen(
            net.request(info.url, {"User-Agent": USER_AGENT}),
            timeout=CONNECT_TIMEOUT,
        ) as response:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            with open(target, "wb") as handle:
                while chunk := response.read(256 * 1024):
                    handle.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
    except (urllib.error.URLError, OSError) as exc:
        target.unlink(missing_ok=True)
        raise UpdateError(f"Download failed: {exc}") from None

    if digest.hexdigest() != info.sha256:
        target.unlink(missing_ok=True)
        raise UpdateError(
            "Checksum mismatch — the download was corrupted or tampered with. "
            "Update cancelled."
        )
    return target


def reveal(path: Path) -> None:
    """Show a file in Finder or Explorer. Best effort; never raises."""
    try:
        if IS_MACOS:
            subprocess.Popen(["open", "-R", str(path)])
        elif IS_WINDOWS:
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent)])
    except Exception:
        pass


def apply_update(downloaded: Path, relaunch: bool = True) -> None:
    """Swap the new build in and restart. Does not return if relaunch succeeds."""
    if not getattr(sys, "frozen", False):
        raise UpdateError(
            "Updates only apply to the packaged app. Running from source — "
            "use git or rebuild instead."
        )

    if IS_MACOS:
        # Deliberately not automatic. A macOS app is a signed directory, and
        # rewriting anything inside it invalidates the signature — after which
        # Gatekeeper refuses to open the app at all, leaving the user worse off
        # than before the update. Replacing the whole bundle while it is
        # running is its own hazard. So verify the download, hand it over, and
        # let the user drop it into Applications.
        reveal(downloaded)
        raise UpdateError(
            f"JARVIS {downloaded.name} has been downloaded and its checksum "
            "verified.\n\n"
            "On macOS the app replaces itself by hand: quit JARVIS, unzip the "
            "download, and drag the new JARVIS into Applications, replacing "
            "the old one. Your settings, addons and images are kept — they "
            "live in Application Support, not inside the app."
        )

    live = Path(sys.executable).resolve()
    retired = live.with_name(live.stem + OLD_SUFFIX)

    if not downloaded.exists() or downloaded.stat().st_size == 0:
        raise UpdateError("The downloaded update is missing or empty.")

    retired.unlink(missing_ok=True)
    try:
        live.rename(retired)  # allowed while running; deletion is not
    except OSError as exc:
        raise UpdateError(f"Could not replace the running app: {exc}") from None

    try:
        downloaded.replace(live)
    except OSError as exc:
        # The rollback can fail too — antivirus holding the handle is the
        # usual cause, and it is exactly the case where the original code left
        # nothing at all at JARVIS.exe while raising a raw OSError the UI did
        # not catch. Losing the app outright is far worse than a failed
        # update, so say precisely how to get it back.
        try:
            retired.rename(live)
        except OSError:
            raise UpdateError(
                f"The update could not be installed ({exc}), and the previous "
                "version could not be restored automatically.\n\n"
                "Nothing has been lost — your app is still there under another "
                "name. To put it back, open this folder:\n"
                f"  {live.parent}\n"
                f"and rename '{retired.name}' to '{live.name}'."
            ) from None
        raise UpdateError(f"Could not install the update: {exc}") from None

    if relaunch:
        try:
            from .config import fresh_process_env

            subprocess.Popen([str(live)], cwd=str(live.parent), close_fds=True, env=fresh_process_env())
        except OSError as exc:
            # The update is already on disk, so this is recoverable — but the
            # dialog would otherwise sit on "Restarting..." for ever.
            raise UpdateError(
                f"The update installed, but JARVIS could not restart itself "
                f"({exc}). Close JARVIS and open it again to finish."
            ) from None
        os._exit(0)


def cleanup_previous_update() -> None:
    """Delete the retired EXE left behind by the last update. Best effort."""
    try:
        base = get_base_dir()
        for leftover in base.glob(f"*{OLD_SUFFIX}"):
            leftover.unlink(missing_ok=True)
        (base / DOWNLOAD_NAME).unlink(missing_ok=True)
    except OSError:
        pass
