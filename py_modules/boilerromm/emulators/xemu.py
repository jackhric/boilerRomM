"""xemu (Xbox), run from the project's own AppImage."""
import os
import re
import shutil
import tempfile
import tomllib
from typing import Any

from .base import Command, Emulator, Firmware, md5_of
from .releases import Source

TAG = "v0.8.139"

PLATFORM = "xbox"
MCPX = "mcpx_1.0.bin"
HDD = "xbox_hdd.qcow2"
EEPROM = "xbox_eeprom.bin"

# MCPX 1.0 checksum from https://xemu.app/docs/required-files/. The two BIOS images are the modded retail
# "Complex 4627" builds that boot unsigned software; their checksums are as listed by Batocera (Complex_4627.bin,
# also Recalbox) and ROCKNIX (Complex_4627v1.03.bin), as xemu's docs name the BIOS but give no checksum.
BOOT_ROM = Firmware(PLATFORM, MCPX, "d49c52a4102f6df7bcf8d0617ac475ed")
BIOS = (
    Firmware(PLATFORM, "Complex_4627.bin", "39cee882148a87f93cb440b99dde3ceb"),
    Firmware(PLATFORM, "Complex_4627v1.03.bin", "21445c6f28fca7285b0f167ea770d1e5"),
)
# A formatted disk has no checksum to know it by: it changes every time the console runs.
DISK = Firmware(PLATFORM, HDD, "")

QCOW2_MAGIC = b"QFI\xfb"
# The boot ROM is 512 bytes and the BIOS images 256 KiB to 1 MiB: nothing bigger is hashed, so a disk image never is.
ROM_MAX = 2 << 20

TomlValue = str | bool
Toml = dict[str, dict[str, TomlValue]]

_HEADER = re.compile(r"^\s*(\[\[?)\s*([^\]]+?)\s*\]\]?\s*(#.*)?$")
_KEY = re.compile(r"^\s*([A-Za-z0-9_-]+)\s*=")


def _value(value: TomlValue) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _apply(lines: list[str], section: str, items: dict[str, TomlValue], overwrite: bool) -> None:
    start, end = -1, len(lines)
    for i, line in enumerate(lines):
        header = _HEADER.match(line)
        if not header:
            continue
        if start >= 0:
            end = i
            break
        if header.group(1) == "[" and re.sub(r"\s*\.\s*", ".", header.group(2)) == section:
            start = i
    if start < 0:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"[{section}]")
        lines.extend(f"{k} = {_value(v)}" for k, v in items.items())
        return
    seen = set()
    for i in range(start + 1, end):
        key = _KEY.match(lines[i])
        if key and key.group(1) in items:
            seen.add(key.group(1))
            if overwrite:
                lines[i] = f"{key.group(1)} = {_value(items[key.group(1)])}"
    at = end
    while at > start + 1 and not lines[at - 1].strip():
        at -= 1
    lines[at:at] = [f"{k} = {_value(v)}" for k, v in items.items() if k not in seen]


def update_toml(path: str, values: Toml | None = None, defaults: Toml | None = None) -> None:
    """Sets keys in the tables of a TOML file, keeping the rest as written. `values` are always written, `defaults`
    only where the key is not there yet."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
        tomllib.loads(text)
    except (OSError, ValueError):
        text = ""  # xemu refuses to start on a file it cannot parse, so a broken one is better replaced
    lines = text.splitlines()
    for sections, overwrite in ((defaults, False), (values, True)):
        for section, items in (sections or {}).items():
            _apply(lines, section, items, overwrite)
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".xemu.toml-")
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


def is_disk_image(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) == QCOW2_MAGIC
    except OSError:
        return False


class Xemu(Emulator):
    year = 2001
    accepts = ".bin, .qcow2"
    firmware_set = True

    id = "xemu"
    name = "xemu"
    system = "Xbox"
    platforms = (PLATFORM,)
    requires = "a boot ROM, a BIOS and a hard disk image"
    source = Source("xemu-project/xemu", r"^xemu-[\d.]+-x86_64\.AppImage$", TAG)
    firmware = (BOOT_ROM, *BIOS, DISK)

    @property
    def toml(self) -> str:
        return os.path.join(self.config_dir, "xemu.toml")

    @property
    def disk(self) -> str:
        """The disk image xemu runs from. Xbox saves live inside it, and in the EEPROM beside it, so both sit with the
        user's saves: an uninstall leaves them, and a disk image from the server is never copied over them."""
        return os.path.join(self.layout.saves(PLATFORM, self.id), HDD)

    @property
    def eeprom(self) -> str:
        # xemu writes a new EEPROM at this path when there is none.
        return os.path.join(self.layout.saves(PLATFORM, self.id), EEPROM)

    @property
    def disk_source(self) -> str:
        return os.path.join(self.layout.bios(PLATFORM), HDD)

    def _roms(self) -> dict[str, str]:
        """The boot ROM and BIOS images present, by checksum: file name -> path, whatever the file is called."""
        known = {f.md5: f for f in (BOOT_ROM, *BIOS)}
        folder = self.layout.bios(PLATFORM)
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            return {}
        found: dict[str, str] = {}
        for name in names:
            path = os.path.join(folder, name)
            if not os.path.isfile(path) or os.path.getsize(path) > ROM_MAX:
                continue
            match = known.get(md5_of(path))
            if match:
                found.setdefault(match.name, path)
        return found

    def _bios_path(self, roms: dict[str, str]) -> str:
        # "Complex 4627" is what xemu's docs say people have most success with.
        return next((roms[f.name] for f in BIOS if f.name in roms), os.path.join(self.layout.bios(PLATFORM), BIOS[0].name))

    # Firmware
    def _has_disk(self) -> bool:
        return os.path.isfile(self.disk) or os.path.isfile(self.disk_source)

    def firmware_found(self) -> list[Firmware]:
        roms = self._roms()
        found = [f for f in (BOOT_ROM, *BIOS) if f.name in roms]
        return found + ([DISK] if self._has_disk() else [])

    def firmware_ready(self) -> bool:
        found = {f.name for f in self.firmware_found()}
        return MCPX in found and HDD in found and any(f.name in found for f in BIOS)

    def platform_ready(self, platform: str) -> bool:
        return self.firmware_ready()

    def bios_platforms(self) -> tuple[str, ...]:
        return (PLATFORM,)

    def expected_files(self, platform: str) -> str:
        return f"{MCPX}, {BIOS[0].name}, {HDD}"

    def requirements(self) -> list[dict[str, Any]]:
        found = [f.name for f in self.firmware_found()]
        bios = next((n for n in found if n in {f.name for f in BIOS}), "")
        one = lambda label, name: {"label": label, "platform": PLATFORM, "names": [name], "files": name, "found": name if name in found else "",  # noqa: E731
                                   "ready": name in found, "optional": False}
        return [one("Boot ROM", MCPX),
                {"label": "BIOS", "platform": PLATFORM, "names": [f.name for f in BIOS], "files": BIOS[0].name, "found": bios, "ready": bool(bios), "optional": False},
                one("Hard disk image", HDD)]

    def compatible(self, entry: dict[str, Any]) -> bool:
        name = str(entry.get("file_name", "")).lower()
        if name == HDD:
            return True
        md5 = (entry.get("md5_hash") or "").lower()
        if md5:
            return any(f.md5 == md5 for f in (BOOT_ROM, *BIOS))
        return name in {f.name.lower() for f in self.firmware}

    def firmware_label(self) -> str:
        found = self.firmware_found()
        if not found:
            return ""
        if self.firmware_ready():
            return next(f.name for f in found if f in BIOS)
        return f"{len(found)} of 3 files"

    def add_firmware(self, path: str) -> Firmware | None:
        if is_disk_image(path):
            match = DISK
        else:
            digest = md5_of(path) if os.path.getsize(path) <= ROM_MAX else ""
            match = next((f for f in (BOOT_ROM, *BIOS) if f.md5 == digest), None)
        if match:
            folder = self.layout.bios(PLATFORM)
            os.makedirs(folder, exist_ok=True)
            shutil.copyfile(path, os.path.join(folder, match.name))
        return match

    def remove_firmware(self) -> None:
        # The disk image is not firmware to throw away once a game has saved to it.
        for path in self._roms().values():
            os.unlink(path)

    # Config
    def _seed_disk(self) -> None:
        if os.path.exists(self.disk) or not os.path.isfile(self.disk_source):
            return
        os.makedirs(os.path.dirname(self.disk), exist_ok=True)
        part = self.disk + ".part"
        try:
            shutil.copyfile(self.disk_source, part)
            os.replace(part, self.disk)
        finally:
            try:
                os.unlink(part)
            except OSError:
                pass

    def configure(self) -> None:
        self._seed_disk()
        roms = self._roms()
        update_toml(
            self.toml,
            values={
                # Until it is false xemu opens its setup screen and does not start the game.
                "general": {"show_welcome": False},
                "sys.files": {
                    "bootrom_path": roms.get(MCPX, os.path.join(self.layout.bios(PLATFORM), MCPX)),
                    "flashrom_path": self._bios_path(roms),
                    "hdd_path": self.disk,
                    "eeprom_path": self.eeprom,
                },
            },
            defaults={
                "general.updates": {"check": False},
                "display.window": {"fullscreen_on_startup": True},
            },
        )

    def command(self, rom: str, platform: str = "") -> Command:
        # xemu keeps its config where SDL_GetPrefPath says (under XDG_DATA_HOME) unless told where it is.
        return Command([self.executable, "-config_path", self.toml, "-full-screen", "-dvd_path", rom], self.env())
