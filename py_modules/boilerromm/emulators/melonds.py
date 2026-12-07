"""melonDS (Nintendo DS), run from the project's own AppImage."""
import asyncio
import json
import os
import re
import shutil
import tempfile
import zipfile
from typing import Any

from . import releases
from .base import Command, Emulator, Firmware
from .progress import Session
from .releases import Source

TAG = "1.1"

# File names and checksums as listed by RetroDECK's melonDS component.
BIOS7 = Firmware("nds", "bios7.bin", "df692a80a5b1bc90728bc3dfc76cd948")
BIOS9 = Firmware("nds", "bios9.bin", "a392174eb3e572fed6447e956bde4b25")
FIRMWARE = Firmware("nds", "firmware.bin", "e45033d9b0fa6b0de071292bba7c9d13")

# melonDS has no gamepad mapping out of the box: every Joystick key is -1. These are SDL joystick button indices
# of an Xbox-style pad, which is what Steam Input presents, with the DS face buttons laid out by position
# (DS A is the right-hand button). A d-pad direction is a hat: 0x100 plus the SDL_HAT_* bit (EmuInstanceInput.cpp).
JOYSTICK = {"A": 1, "B": 0, "X": 3, "Y": 2, "L": 4, "R": 5, "Select": 6, "Start": 7,
            "Up": 0x101, "Right": 0x102, "Down": 0x104, "Left": 0x108}

Sections = dict[str, dict[str, str]]

_HEADER = re.compile(r"^\s*\[([^\[\]]+)\]\s*(#.*)?$")


def _quote(value: str) -> str:
    return json.dumps(value)


def _span(lines: list[str], section: str) -> tuple[int, int] | None:
    inside, begin = False, 0
    for i, line in enumerate(lines):
        m = _HEADER.match(line)
        if not m:
            continue
        if inside:
            return begin, i
        if m.group(1).strip() == section:
            inside, begin = True, i + 1
    return (begin, len(lines)) if inside else None


def _set(lines: list[str], section: str, key: str, value: str, overwrite: bool) -> None:
    span = _span(lines, section)
    if span is None:
        lines += [f"[{section}]", f"{key} = {value}"]
        return
    begin, end = span
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for i in range(begin, end):
        if pattern.match(lines[i]):
            if overwrite:
                lines[i] = f"{key} = {value}"
            return
    while end > begin and not lines[end - 1].strip():
        end -= 1
    lines.insert(end, f"{key} = {value}")


def _update_toml(path: str, values: Sections, defaults: Sections) -> None:
    """Sets keys of a TOML file, given as TOML literals, keeping the rest as melonDS or the user wrote it.
    `values` are always written; `defaults` only where the key is not there yet."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, ValueError):
        lines = []
    for sections, overwrite in ((defaults, False), (values, True)):
        for section, items in sections.items():
            for key, value in items.items():
                _set(lines, section, key, value, overwrite)
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".melonDS.toml-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class MelonDs(Emulator):
    year = 2004
    accepts = ".bin"
    firmware_set = True

    id = "melonds"
    name = "melonDS"
    system = "Nintendo DS"
    platforms = ("nds",)
    requires = "a DS BIOS and firmware (optional)"
    files_optional = True
    source = Source("melonDS-emu/melonDS", r"^melonDS-.*-appimage-x86_64\.zip$", TAG)
    firmware = (BIOS7, BIOS9, FIRMWARE)

    def requirements(self) -> list[dict[str, Any]]:
        found = {f.name for f in self.firmware_found()}
        return [{"label": label, "platform": "nds", "names": [f.name], "files": f.name, "found": f.name if f.name in found else "", "ready": f.name in found, "optional": True}
                for label, f in (("ARM7 BIOS", BIOS7), ("ARM9 BIOS", BIOS9), ("Firmware", FIRMWARE))]

    @property
    def toml(self) -> str:
        # melonDS keeps its config in a melonDS folder under the XDG config folder (pathInit in main.cpp).
        return os.path.join(self.config_dir, "melonDS", "melonDS.toml")

    # Build
    async def install(self, session: Session, tag: str = "") -> str:
        archive = self.executable + ".zip"
        release = await releases.fetch(session, self.source, tag, archive)
        try:
            await asyncio.to_thread(self._unpack, archive)
        finally:
            os.unlink(archive)
        with open(self.version_file, "w", encoding="utf-8") as f:
            f.write(f"{release.tag}\n{self.version_label(release.tag, release.title)}")
        return release.tag

    def _unpack(self, archive: str) -> None:
        part = self.executable + ".part"
        try:
            with zipfile.ZipFile(archive) as z:
                name = next((n for n in z.namelist() if n.endswith(".AppImage")), None)
                if name is None:
                    raise releases.ReleaseError(f"{os.path.basename(archive)}: the archive holds no AppImage")
                with z.open(name) as src, open(part, "wb") as dst:
                    shutil.copyfileobj(src, dst)
            os.chmod(part, 0o755)
            os.replace(part, self.executable)
        except zipfile.BadZipFile as e:
            raise releases.ReleaseError(f"{os.path.basename(archive)}: the download is damaged") from e
        finally:
            try:
                os.unlink(part)
            except OSError:
                pass

    # Firmware
    # melonDS runs DS games with its built-in replacement BIOS and a generated firmware, so nothing is needed to start;
    # real dumps are only more accurate.
    def firmware_ready(self) -> bool:
        return True

    def platform_ready(self, platform: str) -> bool:
        found = {f.name for f in self.firmware_found()}
        return all(f.name in found for f in self.firmware)

    # Config
    def configure(self) -> None:
        bios = self.layout.bios("nds")
        paths = {f.name: os.path.join(bios, f.name) for f in self.firmware}
        # With the flag on and a file missing, melonDS stops at an error dialog instead of falling back.
        external = all(os.path.isfile(p) for p in paths.values())
        _update_toml(
            self.toml,
            values={
                "Instance0": {
                    "SaveFilePath": _quote(self.layout.saves("nds", self.id)),
                    "SavestatePath": _quote(self.layout.states("nds", self.id)),
                },
                "DS": {
                    "BIOS9Path": _quote(paths[BIOS9.name]),
                    "BIOS7Path": _quote(paths[BIOS7.name]),
                    "FirmwarePath": _quote(paths[FIRMWARE.name]),
                },
                "Emu": {"ExternalBIOSEnable": "true" if external else "false"},
            },
            defaults={
                "Instance0": {"JoystickID": "0"},
                "Instance0.Joystick": {k: str(v) for k, v in JOYSTICK.items()},
                "Mouse": {"Hide": "true"},
            },
        )

    def command(self, rom: str, platform: str = "") -> Command:
        return Command([self.executable, "--fullscreen", "--", rom], self.env())
