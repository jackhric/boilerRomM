"""Emulator builds published as GitHub release assets: finding one and downloading it."""
import hashlib
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .. import jsonfile
from .progress import Session

API = "https://api.github.com"
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "boilerRomM/1.0"}
CHUNK = 1 << 20


class ReleaseError(Exception):
    pass


class RateLimited(ReleaseError):
    def __init__(self, until: float) -> None:
        self.until = until
        at = time.strftime("%-I:%M %p", time.localtime(until))
        super().__init__(f"GitHub rate limit reached. Try again after {at} or sign in to GitHub.")


@dataclass(frozen=True)
class Source:
    repo: str        # "owner/name"
    asset: str       # regular expression searched in the asset's file name
    tag: str = ""    # "" for the latest release


@dataclass(frozen=True)
class Release:
    tag: str
    name: str
    url: str
    size: int
    sha256: str      # "" when the release does not publish one
    title: str = ""  # the release's own name, where the tag is not what people call the version


@dataclass(frozen=True)
class Version:
    tag: str
    prerelease: bool
    published: str   # ISO date
    title: str = ""


# What is kept of a release: enough to list it and download its build. Vita3K reads its build number at the top of the
# notes; the rest of them is most of what GitHub sends.
KEPT = ("tag_name", "name", "prerelease", "draft", "published_at")
BODY_KEPT = 1000
KEPT_ASSET = ("name", "size", "digest", "browser_download_url")


def _slim(data: Any) -> Any:  # noqa: ANN401
    if isinstance(data, list):
        return [_slim(r) for r in data]
    if not isinstance(data, dict):
        return data
    return {**{k: data.get(k) for k in KEPT}, "body": (data.get("body") or "")[:BODY_KEPT], "assets": [{k: a.get(k) for k in KEPT_ASSET} for a in data.get("assets") or []]}


class Api:
    """GitHub's API as the emulators ask it. Without a sign-in GitHub allows 60 requests an hour for the whole device,
    so answers are kept on disk for FRESH seconds and across restarts, a release already listed is installed without
    asking again, and once the limit is used up what is kept serves until it resets."""
    FRESH = 600

    def __init__(self, path: str = "", token: str = "", on_rejected: Callable[[], None] = lambda: None) -> None:
        self.path, self.token, self.on_rejected = path, token, on_rejected
        self.limited_until = 0.0
        self._kept: dict[str, dict[str, Any]] | None = None

    def _cache(self) -> dict[str, dict[str, Any]]:
        if self._kept is None:
            self._kept = {}
            if self.path:
                try:
                    with open(self.path, encoding="utf-8") as f:
                        self._kept = json.load(f)
                except (OSError, ValueError):
                    pass
        return self._kept

    def _keep(self, url: str, etag: str, data: Any) -> None:  # noqa: ANN401
        self._cache()[url] = {"at": time.time(), "etag": etag, "data": data}
        if self.path:
            try:
                jsonfile.write(self.path, self._cache(), indent=None)
            except OSError:
                pass

    def clear(self) -> None:
        self._kept, self.limited_until = {}, 0.0
        if self.path:
            try:
                os.unlink(self.path)
            except OSError:
                pass

    @property
    def limited(self) -> bool:
        return time.time() < self.limited_until

    def listed(self, source: Source, tag: str, fresh: float | None = FRESH) -> dict[str, Any] | None:
        """The release `tag` from an answer already kept for the source; any age when `fresh` is None."""
        prefix = f"{API}/repos/{source.repo}/releases"
        for url, kept in self._cache().items():
            if not url.startswith(prefix) or (fresh is not None and time.time() - kept["at"] >= fresh):
                continue
            data = kept["data"]
            for release in data if isinstance(data, list) else [data]:
                if isinstance(release, dict) and release.get("tag_name") == tag:
                    return release
        return None

    async def get(self, session: Session, source: Source, path: str, fresh: bool = True) -> Any:  # noqa: ANN401
        """The answer at `path`; one kept from the last FRESH seconds will do unless `fresh` is False."""
        url = f"{API}/repos/{source.repo}/{path}"
        kept = self._cache().get(url)
        if fresh and kept and time.time() - kept["at"] < self.FRESH:
            return kept["data"]
        if self.limited:
            if kept:
                return kept["data"]
            raise RateLimited(self.limited_until)
        headers = dict(HEADERS)
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if kept and kept.get("etag"):
            headers["If-None-Match"] = kept["etag"]
        async with session.get(url, headers=headers) as r:
            if r.status == 304 and kept:
                self._keep(url, kept["etag"], kept["data"])
                return kept["data"]
            if r.status == 401 and self.token:
                self.token = ""
                self.on_rejected()
                return await self.get(session, source, path, fresh)
            # A 403 or 429 is a limit when GitHub says so: none left this hour, or wait this long.
            if r.status in (403, 429) and (r.headers.get("x-ratelimit-remaining") == "0" or r.headers.get("retry-after")):
                wait = r.headers.get("retry-after")
                self.limited_until = time.time() + float(wait) if wait else float(r.headers.get("x-ratelimit-reset") or time.time() + 3600)
                if kept:
                    return kept["data"]
                raise RateLimited(self.limited_until)
            if r.status != 200:
                raise ReleaseError(f"{source.repo} {path}: HTTP {r.status}")
            data = _slim(await r.json())
            self._keep(url, r.headers.get("ETag", ""), data)
            return data


api = Api()


async def versions(session: Session, source: Source, recent: int = 20) -> list[Version]:
    """The builds worth offering: the latest stable release, then the `recent` newest releases of any kind."""
    found = []
    try:
        found.append(await api.get(session, source, "releases/latest"))
    except RateLimited:
        raise
    except ReleaseError:
        pass  # a project that only publishes prereleases has no "latest"
    if recent:
        found += await api.get(session, source, f"releases?per_page={recent}")
    out: dict[str, Version] = {}
    for release in found:
        has_build = any(re.search(source.asset, a["name"]) for a in release.get("assets", []))
        if has_build and not release.get("draft"):
            out.setdefault(release["tag_name"], Version(release["tag_name"], bool(release.get("prerelease")), (release.get("published_at") or "")[:10],
                                                           release.get("name") or ""))
    return list(out.values())


async def release(session: Session, source: Source, tag: str = "", fresh: bool = True) -> dict[str, Any]:
    """The release `tag`, or the one the source names when no tag is given, or else the latest. With `fresh` False,
    GitHub is asked even when the release was listed a moment ago."""
    tag = tag or source.tag
    if not tag:
        return await api.get(session, source, "releases/latest", fresh)
    try:
        return (fresh and api.listed(source, tag)) or await api.get(session, source, f"releases/tags/{tag}", fresh)
    except RateLimited:
        # Its download links are not API requests, so a release kept from any time still installs.
        older = api.listed(source, tag, fresh=None)
        if older:
            return older
        raise


async def find(session: Session, source: Source, tag: str = "", fresh: bool = True) -> Release:
    """The source's build in the release `tag`, or in the release the source names when no tag is given."""
    data = await release(session, source, tag, fresh)
    for a in data.get("assets", []):
        if re.search(source.asset, a["name"]):
            digest = a.get("digest") or ""
            return Release(data["tag_name"], a["name"], a["browser_download_url"], a["size"],
                           digest.removeprefix("sha256:") if digest.startswith("sha256:") else "", data.get("name") or "")
    raise ReleaseError(f"{source.repo} {data.get('tag_name', '')}: no asset matches {source.asset}")


async def fetch(session: Session, source: Source, tag: str, dest: str) -> Release:
    """Finds the build and downloads it to `dest`. A release kept from a few minutes ago can be out of date (its builds
    still uploading, or replaced under the same tag), so a build that cannot be had from it is looked up again once."""
    try:
        build = await find(session, source, tag)
        await download(session, build, dest)
    except RateLimited:
        raise
    except ReleaseError:
        build = await find(session, source, tag, fresh=False)
        await download(session, build, dest)
    return build


async def download(session: Session, release: Release, dest: str) -> None:
    """Writes the asset to `dest` as an executable; a download that does not match the release leaves nothing behind."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    digest, size = hashlib.sha256(), 0
    try:
        async with session.get(release.url, headers={"User-Agent": HEADERS["User-Agent"]}) as r:
            if r.status != 200:
                raise ReleaseError(f"{release.name}: HTTP {r.status}")
            with open(part, "wb") as f:
                async for chunk in r.content.iter_chunked(CHUNK):
                    f.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
        if size != release.size:
            raise ReleaseError(f"{release.name}: got {size} bytes, expected {release.size}")
        if release.sha256 and digest.hexdigest() != release.sha256:
            raise ReleaseError(f"{release.name}: checksum does not match the release")
        os.chmod(part, 0o755)
        os.replace(part, dest)
    except BaseException:
        try:
            os.unlink(part)
        except OSError:
            pass
        raise
