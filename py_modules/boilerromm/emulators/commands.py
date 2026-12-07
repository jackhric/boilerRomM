"""What `App` does with emulators: installing them, their firmware, and the command that starts a game."""
import asyncio
import os
import shlex
import tempfile
import time
from collections.abc import Awaitable, Callable
from typing import Any

from .. import emulators
from ..core import Core
from ..emulators import github, releases
from ..emulators.progress import Counted
from ..games.install import Target


def update_for(versions: list[dict[str, Any]], tag: str, name: str) -> str:
    """The tag of the newest stable build when it is newer than the installed one; "" when there is nothing to update to.
    A build released under a tag that moves (Vita3K's "continuous") is told apart by its name."""
    stable = [v for v in versions if not v["prerelease"]]
    newest = max(stable, key=lambda v: v["published"] or "", default=None)
    if not newest or (newest["tag"], newest["name"]) == (tag, name):
        return ""
    installed = next((v for v in versions if v["tag"] == tag and v["tag"] != newest["tag"]), None)
    if installed and installed["published"] >= newest["published"]:
        return ""  # a pre-release chosen over it, or the same build
    return str(newest["tag"])


class EmulatorCommands(Core):
    async def _emulator_task(self, emulator_id: str, doing: str, work: Callable[[emulators.Emulator], Awaitable[None]]) -> dict[str, Any]:
        emulator = self.emulators.get(emulator_id)
        if not emulator:
            raise ValueError("Unknown emulator")
        if self._emulator_busy.get(emulator_id):
            return self.state()
        self._emulator_busy[emulator_id] = doing
        self._emulator_error.pop(emulator_id, None)
        self._changed()
        try:
            await work(emulator)
        except Exception as e:
            self.log.warning("%s %s failed: %s", doing, emulator_id, e)
            self._emulator_error[emulator_id] = str(e) or type(e).__name__
        finally:
            self._emulator_busy.pop(emulator_id, None)
        self._changed()
        return self.state()

    async def emulator_versions(self, emulator_id: str) -> dict[str, Any]:
        """The builds on offer, or why GitHub could not say; `releases.api` keeps its answers, so asking again is cheap."""
        emulator = self.emulators.get(emulator_id)
        if not emulator:
            raise ValueError("Unknown emulator")
        try:
            async with self._release_session() as session:
                return {"versions": await emulator.versions(session), "error": ""}
        except Exception as e:
            self.log.warning("versions of %s: %s", emulator_id, e)
            return {"versions": [], "error": str(e) or type(e).__name__}
        finally:
            self._changed()  # a request may have used up GitHub's limit, which the GitHub row shows

    # GitHub
    def _github_state(self) -> dict[str, Any]:
        return {"available": bool(github.CLIENT_ID), "user": self.settings.github_user, "signed_in": bool(self.settings.github_token),
                "limited_until": releases.api.limited_until if releases.api.limited else 0, "error": self.github_error,
                "signin": self.github.state.as_dict()}

    async def _github_token(self, token: str, user: str) -> None:
        self.settings.github_token, self.settings.github_user = token, user
        self.store.save(self.settings)
        releases.api.token, releases.api.limited_until = token, 0.0
        self.github_error = ""

    def _github_rejected(self) -> None:
        self.settings.github_token, self.settings.github_user = "", ""
        self.store.save(self.settings)
        self.github_error = "GitHub sign-in expired. Sign in again."
        self._changed()

    async def start_github_signin(self) -> dict[str, Any]:
        await self.github.start()
        return self.state()

    async def cancel_github_signin(self) -> dict[str, Any]:
        await self.github.cancel()
        return self.state()

    async def github_sign_out(self) -> dict[str, Any]:
        await self.github.cancel()
        self.settings.github_token, self.settings.github_user = "", ""
        self.store.save(self.settings)
        releases.api.token, self.github_error = "", ""
        self._changed()
        return self.state()

    def _downloaded(self, emulator_id: str, done: int, total: int) -> None:
        self._emulator_progress[emulator_id] = (done, total)
        # A download reports every chunk; the screen needs a few updates a second.
        if time.monotonic() - self._progress_sent > 0.3:
            self._progress_sent = time.monotonic()
            self._changed()

    async def emulator_install(self, emulator_id: str, tag: str = "") -> dict[str, Any]:
        async def work(emulator: emulators.Emulator) -> None:
            try:
                async with self._release_session() as session:
                    await emulator.install(Counted(session, lambda done, total: self._downloaded(emulator.id, done, total)), tag)
                emulator.prepare()
            finally:
                self._emulator_progress.pop(emulator.id, None)
            if self._updates.get(emulator.id) == emulator.version:
                self._updates.pop(emulator.id)
            if emulator.bios_platforms():
                # A step of its own on screen: it can take minutes, and is not the emulator downloading.
                self._emulator_busy[emulator.id] = "firmware"
                self._changed()
                await self._auto_bios(emulator)
        return await self._emulator_task(emulator_id, "installing", work)

    async def emulators_install_all(self) -> dict[str, Any]:
        """Installs every emulator that is not installed, one after another, in the background. Each stands alone:
        one that fails is reported on its own row and the rest carry on."""
        waiting = [e.id for e in self.emulators.values() if not e.version and not self._emulator_busy.get(e.id)]
        return self._queue(waiting, "queued", self.emulator_install)

    async def emulators_update_all(self) -> dict[str, Any]:
        """Moves every emulator with an update to its project's newest stable build, the same way as installing them all."""
        waiting = [e.id for e in self.emulators.values() if e.version and self._updates.get(e.id) and not self._emulator_busy.get(e.id)]
        return self._queue(waiting, "update_queued", self._emulator_update)

    async def _emulator_update(self, emulator_id: str) -> None:
        emulator = self.emulators[emulator_id]
        self._emulator_busy[emulator_id] = "checking"
        self._changed()
        try:
            async with self._release_session() as session:
                listed = await emulator.versions(session)
        except Exception as e:
            self.log.warning("checking %s for updates failed: %s", emulator_id, e)
            self._emulator_error[emulator_id] = str(e) or type(e).__name__
            return
        finally:
            self._emulator_busy.pop(emulator_id, None)
            self._changed()
        target = update_for(listed, emulator.version, emulator.version_name)
        if target:
            await self.emulator_install(emulator_id, target)

    async def emulators_check_updates(self, force: bool = False) -> dict[str, Any]:
        """Looks for newer stable builds of the installed emulators, in the background and at most hourly unless forced.
        Each lookup counts against GitHub's hourly limit, though answers already kept serve for free."""
        if self._update_check or (not force and time.time() - self._updates_checked < 3600):
            return self.state()
        self._update_check = asyncio.create_task(self._check_updates())
        self._changed()
        return self.state()

    async def _check_updates(self) -> None:
        try:
            async with self._release_session() as session:
                for emulator in [e for e in self.emulators.values() if e.version]:
                    try:
                        listed = await emulator.versions(session)
                    except Exception as e:
                        self.log.warning("checking %s for updates failed: %s", emulator.id, e)
                        continue
                    self._updates[emulator.id] = update_for(listed, emulator.version, emulator.version_name)
            self._updates_checked = time.time()
        finally:
            self._update_check = None
            self._changed()

    def _queue(self, waiting: list[str], doing: str, work: Callable[[str], Awaitable[Any]]) -> dict[str, Any]:
        for emulator_id in waiting:
            self._emulator_busy[emulator_id] = doing
            self._emulator_error.pop(emulator_id, None)
        if waiting:
            previous = self._install_all
            self._install_all = asyncio.create_task(self._run_queued(waiting, doing, work, previous))
        self._changed()
        return self.state()

    async def _run_queued(self, waiting: list[str], doing: str, work: Callable[[str], Awaitable[Any]],
                          previous: asyncio.Task[None] | None) -> None:
        try:
            if previous:
                await asyncio.gather(previous, return_exceptions=True)
            for emulator_id in waiting:
                self._emulator_busy.pop(emulator_id, None)
                await work(emulator_id)
        finally:
            for emulator_id in waiting:
                if self._emulator_busy.get(emulator_id) == doing:
                    self._emulator_busy.pop(emulator_id, None)

    async def emulator_uninstall(self, emulator_id: str) -> dict[str, Any]:
        async def work(emulator: emulators.Emulator) -> None:
            emulator.uninstall()
            self._updates.pop(emulator.id, None)
        return await self._emulator_task(emulator_id, "uninstalling", work)

    async def emulator_reset(self, emulator_id: str) -> dict[str, Any]:
        async def work(emulator: emulators.Emulator) -> None:
            emulator.reset_config()
        return await self._emulator_task(emulator_id, "resetting", work)

    async def _romm_firmware(self, wanted: list[emulators.Emulator]) -> dict[str, tuple[list[dict[str, Any]], int]]:
        """What RomM holds for each emulator: (the files it can use, how many RomM listed for its platforms)."""
        if not self.client or not self.settings.paired:
            raise RuntimeError("Connect to RomM first")
        ids = {p["fs_slug"]: p["id"] for p in await self.client.platforms()}
        listed: dict[str, list[dict[str, Any]]] = {}
        out = {}
        for emulator in wanted:
            usable, count = [], 0
            for platform in emulator.bios_platforms():
                if platform not in ids:
                    continue
                if platform not in listed:
                    listed[platform] = await self.client.firmware(ids[platform])
                count += len(listed[platform])
                usable += [{**e, "platform": platform} for e in listed[platform] if not e.get("missing_from_fs") and emulator.compatible(e)]
            out[emulator.id] = (usable, count)
        return out

    async def bios_available(self) -> dict[str, Any]:
        """The firmware files on the RomM server each emulator could install, for the emulators' menus. Also sends the
        state again, so files added to the device by hand show up."""
        self._changed()
        wanted = [e for e in self.emulators.values() if e.bios_platforms()]
        try:
            found = await self._romm_firmware(wanted)
        except Exception as e:
            self.log.warning("firmware on RomM was not listed: %s", e)
            return {e.id: [] for e in wanted}
        out = {}
        for emulator in wanted:
            usable = found[emulator.id][0]
            pick = emulator.recommended(usable)
            here = {(f["platform"], f["name"].lower()) for f in emulator.device_files()}
            out[emulator.id] = [{"id": e["id"], "name": e["file_name"], "size": e.get("file_size_bytes") or 0, "platform": e["platform"],
                                 "recommended": not emulator.firmware_set and pick is not None and e["id"] == pick["id"],
                                 "installed": (e["platform"], str(e["file_name"]).lower()) in here} for e in usable]
            # The suggestion leads the menu; a long list of BIOS versions would otherwise bury it.
            out[emulator.id].sort(key=lambda f: not f["recommended"])
        return out

    async def _fetch_bios(self, emulator: emulators.Emulator, only: list[int] | None = None) -> tuple[int, int]:
        """Downloads firmware from RomM for the emulator: (kept, listed). `only` names the files by RomM's id; without
        it, a set is fetched whole and otherwise the one recommended file. Each download goes through the emulator's
        own check, so a file that turns out not to be what it looked like is not kept."""
        client = self.client
        if not client:
            raise RuntimeError("Connect to RomM first")
        usable, listed = (await self._romm_firmware([emulator]))[emulator.id]
        if only:
            chosen = [e for e in usable if e["id"] in only]
        elif emulator.firmware_set:
            chosen = usable
        else:
            chosen = [e for e in [emulator.recommended(usable)] if e]
        kept = 0
        with tempfile.TemporaryDirectory(dir=self.data_dir if os.path.isdir(self.data_dir) else None) as scratch:
            for entry in chosen:
                path = os.path.join(scratch, os.path.basename(entry["file_name"]))
                await client.fetch_firmware(entry["id"], entry["file_name"], path)
                if emulator.add_firmware(path):
                    kept += 1
                os.unlink(path)
        return kept, listed

    async def emulator_bios_install(self, emulator_id: str, firmware_ids: list[int] | None = None) -> dict[str, Any]:
        async def work(emulator: emulators.Emulator) -> None:
            kept, listed = await self._fetch_bios(emulator, [int(i) for i in firmware_ids or []])
            if not kept:
                raise RuntimeError("RomM has no firmware for this emulator" if not listed else "None of RomM's files are ones it can use")
            emulator.prepare()
            await emulator.install_firmware()
        return await self._emulator_task(emulator_id, "fetching", work)

    async def emulator_bios_files(self, emulator_id: str) -> dict[str, Any]:
        """The emulator's files page: one row per thing it needs, with the files on the device and on RomM that cover it."""
        emulator = self.emulators.get(emulator_id)
        if not emulator:
            return {"rows": [], "error": ""}
        self._changed()
        usable: list[dict[str, Any]] = []
        error = ""
        try:
            usable = (await self._romm_firmware([emulator]))[emulator.id][0]
        except Exception as e:
            error = str(e) or "RomM could not be reached"
        pick = None if emulator.firmware_set else emulator.recommended(usable)
        by_md5 = {f.md5: f.name for f in emulator.firmware if f.md5}
        device = emulator.device_files()
        rows = []
        for need in emulator.requirements():
            names = {n.lower() for n in need["names"]}

            def covers(platform: str, *candidates: str, need: dict[str, Any] = need, names: set[str] = names) -> bool:
                return platform == need["platform"] and (not names or any(c.lower() in names for c in candidates if c))

            here = [f for f in device if covers(f["platform"], f["name"], f["firmware"])]
            have = {f["name"].lower() for f in here}
            options = [{"id": e["id"], "name": e["file_name"], "size": e.get("file_size_bytes") or 0, "recommended": e is pick,
                        "installed": str(e["file_name"]).lower() in have}
                       for e in usable if covers(e["platform"], str(e["file_name"]), by_md5.get((e.get("md5_hash") or "").lower(), ""))]
            options.sort(key=lambda o: not o["recommended"])
            rows.append({**{k: need[k] for k in ("label", "platform", "files", "found", "ready", "optional")},
                         "device": [{"name": f["name"], "size": f["size"]} for f in here], "options": options})
        return {"rows": rows, "error": error}

    async def emulator_bios_remove_file(self, emulator_id: str, platform: str, names: list[str]) -> dict[str, Any]:
        async def work(emulator: emulators.Emulator) -> None:
            for name in names:
                emulator.remove_device_file(platform, name)
        return await self._emulator_task(emulator_id, "removing", work)

    async def emulator_bios_uninstall(self, emulator_id: str) -> dict[str, Any]:
        async def work(emulator: emulators.Emulator) -> None:
            emulator.remove_firmware()
        return await self._emulator_task(emulator_id, "removing", work)

    def _bios_missing(self, emulator: emulators.Emulator, slug: str = "") -> bool:
        """Whether the emulator lacks firmware it cannot run without: for `slug`'s games, or for any of its platforms."""
        needed = [p for p in emulator.bios_platforms() if not slug or p == slug]
        return any(not emulator.platform_ready(p) for p in needed)

    async def _auto_bios(self, emulator: emulators.Emulator, slug: str = "") -> None:
        """Gets missing firmware from RomM without being asked. Quiet: RomM not having it is not an error here, the
        BIOS page and the launch check say what is missing."""
        if emulator.id in self._bios_fetching:
            return
        self._bios_fetching.add(emulator.id)
        try:
            if self.settings.paired and self._bios_missing(emulator, slug):
                kept, _ = await self._fetch_bios(emulator)
                if kept:
                    self.log.info("%s: %d firmware files from RomM", emulator.name, kept)
            await emulator.install_firmware()
        except Exception as e:
            self.log.warning("firmware for %s was not set up: %s", emulator.name, e)
        finally:
            self._bios_fetching.discard(emulator.id)
        self._changed()

    def emulator_for(self, slug: str) -> emulators.Emulator | None:
        """The emulator that runs a platform's games; None when boilerRomM has none for it."""
        return next((e for e in self.emulators.values() if slug in e.platforms), None)

    def launch_script(self, rom_id: int) -> str:
        return os.path.join(self.runtime_dir, "launch", f"{int(rom_id)}.sh") if self.runtime_dir else ""

    def write_launch_script(self, slug: str, rom_id: int, target: Target) -> None:
        """Writes what the launcher runs for a game. A Steam shortcut carries only the game's id, so the emulator,
        its version and the ROM folder can all change without the shortcut going stale."""
        path = self.launch_script(rom_id)
        if not path:
            return
        emulator = self.emulator_for(slug)
        if not emulator:
            lines = [f"echo {shlex.quote(f'boilerRomM has no emulator for {slug} games')} >&2", "exit 1"]
        elif not emulator.version:
            lines = [f"echo {shlex.quote(f'{emulator.name} is not installed: install it in boilerRomM settings')} >&2", "exit 1"]
        else:
            emulator.prepare()
            command = emulator.command(emulator.launch_file(target), slug)
            # Steam lists a game while it downloads, so Play can be pressed before the files are whole.
            lines = [f"rom={shlex.quote(target.path)}",
                     'if [[ -e "$rom.part" ]] || { [[ -d "$rom" ]] && compgen -G "$rom/*.part" >/dev/null; }; then',
                     '  echo "boilerRomM: $rom is still downloading" >&2; exit 1',
                     "fi",
                     'if [[ ! -e "$rom" ]]; then echo "boilerRomM: $rom is not on this device" >&2; exit 1; fi']
            lines += [f"export {key}={shlex.quote(value)}" for key, value in command.env.items()]
            lines.append("exec " + " ".join(shlex.quote(arg) for arg in command.argv))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("#!/bin/bash\n" + "\n".join(lines) + "\n")
        os.chmod(path, 0o755)

    def launch_target(self, rom_id: int) -> dict[str, Any]:
        """What a Steam shortcut for this game runs: the launcher with the game's id."""
        game = self.library.games.get(int(rom_id))
        if not game:
            raise ValueError("Unknown game")
        target = self.location.target(game.slug, game.fs_name, game.single_file)
        self.write_launch_script(game.slug, game.rom_id, target)
        return {
            "rom_id": game.rom_id, "name": game.name, "appid": self.shortcuts.appid(game.rom_id),
            "exe": self.launcher or "/usr/bin/false", "start_dir": os.path.dirname(target.path),
            "launch_options": str(game.rom_id), "cover": game.cover_large or game.cover,
            "installed": target.installed, "blocked": self._blocked(game.slug, game.platform),
        }

    def _blocked(self, slug: str, platform: str) -> str:
        """Why a game of this platform cannot start; "" when it can."""
        emulator = self.emulator_for(slug)
        if not emulator:
            return f"boilerRomM has no emulator for {platform}."
        if not emulator.version:
            return f"{emulator.name} is not installed. Install it in Settings, under Emulators."
        if self._bios_missing(emulator, slug):
            return f"{emulator.name} needs {emulator.requires}, and RomM did not have one. Upload it to RomM, then install it from its menu in Settings, under Emulators."
        if slug in emulator.bios_platforms() and not emulator.firmware_installed:
            return f"{emulator.name} could not install its firmware. Try again from its menu in Settings, under Emulators."
        return ""

    async def play_target(self, rom_id: int) -> dict[str, Any]:
        """`launch_target` for a game about to be started, after one more try at getting missing firmware."""
        game = self.library.games.get(int(rom_id))
        if not game:
            raise ValueError("Unknown game")
        emulator = self.emulator_for(game.slug)
        if emulator and emulator.version:
            await self._auto_bios(emulator, game.slug)
        return self.launch_target(rom_id)
