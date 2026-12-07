"""Vita3K (PlayStation Vita), run from the project's own AppImage with its plain SDL window."""
import json
import os
import re
import shutil
import struct
import zipfile
from typing import Any

from ..games.install import Target, launch_file
from .base import Command, Emulator, Firmware, Layout, link_dir
from .progress import Session
from . import releases
from .releases import Source

# Vita3K publishes every build to one release that is replaced in place, so no build can be pinned: this is the newest.
TAG = "continuous"
PUP_MAGIC = b"SCEUF"
MAIN_PUP = "PSVUPDAT.PUP"
FONT_PUP = "PSP2UPDAT.PUP"
FIRMWARE_TIMEOUT_S = 20 * 60
USER = "00"
# Firmware lives in these folders of the Vita's file system.
FIRMWARE_FOLDERS = ("vs0", "os0", "sa0", "pd0", "PUP_DEC")
ARCHIVES = (".vpk", ".zip")
SFO_MAGIC = b"\0PSF"
SFO_DEPTH = 4

# Vita3K installs the content it is given and starts it, but would install it again at every start, so an installed
# game is started by its title ID. Arguments: the installed apps folder, the title ID ("" if unknown), the game.
INSTALL_OR_RUN = '[ -n "$2" ] && [ -d "$1/$2" ] && exec "$0" --frontend sdl --fullscreen -r "$2"; exec "$0" --frontend sdl --fullscreen "$3"'

Scalar = bool | int | str


def _is_pup(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(len(PUP_MAGIC)) == PUP_MAGIC
    except OSError:
        return False


def _filled(path: str) -> bool:
    try:
        return bool(os.listdir(path))
    except OSError:
        return False


def _yaml_value(value: Scalar) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    # A JSON string is a YAML double-quoted scalar.
    return json.dumps(value, ensure_ascii=False) if isinstance(value, str) else str(value)


def _update_yaml(path: str, values: dict[str, Scalar], defaults: dict[str, Scalar]) -> None:
    """Sets top-level `key: value` lines of a YAML file, keeping every other line. `defaults` are added only when the key is missing."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    index: dict[str, int] = {}
    for i, line in enumerate(lines):
        key = re.match(r"([A-Za-z0-9_][^:\s]*):(?:\s|$)", line)
        if key:
            index.setdefault(key.group(1), i)
    added = []
    for key, value in {**{k: v for k, v in defaults.items() if k not in index}, **values}.items():
        line = f"{key}: {_yaml_value(value)}"
        if key in index:
            lines[index[key]] = line
        else:
            added.append(line)
    # Vita3K writes its file as one document, closed by "...": new keys go inside it.
    end = len(lines) - 1
    while end >= 0 and not lines[end].strip():
        end -= 1
    at = end if end >= 0 and lines[end].strip() == "..." else len(lines)
    lines[at:at] = added
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def _sfo(data: bytes) -> dict[str, str]:
    """The text entries of a param.sfo."""
    if data[:4] != SFO_MAGIC:
        return {}
    keys, values, count = struct.unpack_from("<III", data, 8)
    found = {}
    for i in range(count):
        key_at, fmt, length, _, value_at = struct.unpack_from("<HHIII", data, 20 + 16 * i)
        key = data[keys + key_at:data.index(b"\0", keys + key_at)].decode("ascii")
        if fmt in (0x0004, 0x0204):
            found[key] = data[values + value_at:values + value_at + length].rstrip(b"\0").decode("utf-8", "replace")
    return found


def _title_id(path: str) -> str:
    """The title ID of the one game in a .vpk/.zip or a dumped folder; "" when it holds none, or cannot be told."""
    sfos: list[bytes] = []
    try:
        if os.path.isdir(path):
            for folder, names, files in os.walk(path):
                if folder[len(path):].count(os.sep) >= SFO_DEPTH:
                    names.clear()
                if "param.sfo" in files and os.path.basename(folder) == "sce_sys":
                    with open(os.path.join(folder, "param.sfo"), "rb") as f:
                        sfos.append(f.read())
        elif path.lower().endswith(ARCHIVES):
            with zipfile.ZipFile(path) as z:
                sfos = [z.read(n) for n in z.namelist() if n.endswith("sce_sys/param.sfo")]
        info = [_sfo(data) for data in sfos]
    except (OSError, zipfile.BadZipFile, struct.error, ValueError, KeyError):
        return ""
    games = {i["TITLE_ID"] for i in info if i.get("CATEGORY") == "gd" and "TITLE_ID" in i}
    return games.pop() if len(games) == 1 else ""


class Vita3k(Emulator):
    year = 2011
    accepts = ".PUP"
    firmware_set = True

    id = "vita3k"
    name = "Vita3K"
    system = "PlayStation Vita"
    platforms = ("psvita",)
    requires = "PS Vita firmware"
    requirement_label = "Firmware"
    recent_versions = 0
    source = Source("Vita3K/Vita3K", r"^Vita3K-x86_64\.AppImage$", TAG)

    def __init__(self, layout: Layout) -> None:
        super().__init__(layout)
        # Vita3K keeps everything in one folder under XDG_DATA_HOME: this is where it puts its file system by default.
        self.pref_dir = os.path.join(self.data_dir, "Vita3K", "Vita3K")
        self.config = os.path.join(self.config_dir, "Vita3K", "config.yml")
        self.firmware_record = os.path.join(self.home, "firmware.json")

    # Build
    async def _build(self, session: Session) -> str:
        """The release body names the build ("Vita3K Build: 4377"); the title is only "Automatic CI builds"."""
        body = str((await releases.release(session, self.source, TAG)).get("body") or "")
        build = re.search(r"Build:\s*(\d+)", body)
        commit = re.search(r"commit:\s*([0-9a-f]{7})", body)
        if build:
            return f"Build {str(build.group(1))}"
        return str(commit.group(1)) if commit else TAG

    def version_label(self, tag: str, title: str) -> str:
        return tag

    async def versions(self, session: Session) -> list[dict[str, Any]]:
        listed = await super().versions(session)
        name = await self._build(session)
        return [{**v, "name": name} for v in listed]

    async def install(self, session: Session, tag: str = "") -> str:
        name = await self._build(session)
        installed = await super().install(session, tag)
        with open(self.version_file, "w", encoding="utf-8") as f:
            f.write(f"{installed}\n{name}")
        return installed

    # Firmware
    # Sony replaces the PUPs now and then and Vita3K goes by what they hold, so they are recognised by their header.
    def firmware_found(self) -> list[Firmware]:
        folder = self.layout.bios("psvita")
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            return []
        pups = [Firmware("psvita", name, "") for name in names if _is_pup(os.path.join(folder, name))]
        return sorted(pups, key=lambda f: f.name.upper() != MAIN_PUP)

    def bios_platforms(self) -> tuple[str, ...]:
        return ("psvita",)

    def expected_files(self, platform: str) -> str:
        return f"{MAIN_PUP}, {FONT_PUP}"

    def compatible(self, entry: dict[str, Any]) -> bool:
        return str(entry.get("file_name", "")).lower().endswith(".pup")

    def firmware_label(self) -> str:
        names = [f.name for f in self.firmware_found()]
        if names:
            return ", ".join(names) if len(names) <= 2 else f"{len(names)} files"
        return "PS Vita firmware" if self.firmware_installed else ""

    def remove_firmware(self) -> None:
        for f in self.firmware_found():
            os.unlink(os.path.join(self.layout.bios("psvita"), f.name))
        for name in FIRMWARE_FOLDERS:
            shutil.rmtree(os.path.join(self.pref_dir, name), ignore_errors=True)
        try:
            os.unlink(self.firmware_record)
        except OSError:
            pass

    @property
    def firmware_installed(self) -> bool:
        """The main firmware is what Vita3K checks for (vs0); the font package (sa0) only makes text show."""
        return _filled(os.path.join(self.pref_dir, "vs0"))

    def platform_ready(self, platform: str) -> bool:
        return self.firmware_ready()

    def firmware_ready(self) -> bool:
        return self.firmware_installed or bool(self.firmware_found())

    def add_firmware(self, path: str) -> Firmware | None:
        if not _is_pup(path):
            return None
        name = os.path.basename(path)
        # RomM keeps whatever name the file was uploaded with; the font package and the firmware are told apart by it.
        for known in (MAIN_PUP, FONT_PUP):
            if known.removesuffix(".PUP") in name.upper():
                name = known
        folder = self.layout.bios("psvita")
        os.makedirs(folder, exist_ok=True)
        shutil.copyfile(path, os.path.join(folder, name))
        return Firmware("psvita", name, "")

    def _stamp(self, firmware: Firmware) -> str:
        return f"{firmware.name}:{os.path.getsize(os.path.join(self.layout.bios('psvita'), firmware.name))}"

    def _installed_pups(self) -> list[str]:
        try:
            with open(self.firmware_record, encoding="utf-8") as f:
                recorded = json.load(f)
        except (OSError, ValueError):
            return []
        return [s for s in recorded if isinstance(s, str)] if isinstance(recorded, list) and self.firmware_installed else []

    async def install_firmware(self) -> None:
        """Has Vita3K unpack each PUP into its file system, which it does without a window and then exits."""
        done = self._installed_pups()
        pending = [f for f in self.firmware_found() if self._stamp(f) not in done]
        if not pending or not self.version:
            return
        self.prepare()
        failed = []
        for pup in pending:
            if await self.run("--firmware", os.path.join(self.layout.bios("psvita"), pup.name), timeout=FIRMWARE_TIMEOUT_S) == 0:
                done.append(self._stamp(pup))
            else:
                failed.append(pup.name)
        with open(self.firmware_record, "w", encoding="utf-8") as f:
            json.dump(done, f)
        if failed or not self.firmware_installed:
            raise RuntimeError(f"Vita3K could not install {', '.join(failed) or 'the PS Vita firmware'}")

    # Config
    def configure(self) -> None:
        os.makedirs(self.pref_dir, exist_ok=True)
        # Vita3K refuses a pref-path whose folder is missing.
        _update_yaml(
            self.config,
            values={"pref-path": self.pref_dir, "initial-setup": True, "show-welcome": False, "check-for-updates-mode": 0,
                    "boot-apps-full-screen": True},
            defaults={"discord-rich-presence": False},
        )
        link_dir(os.path.join(self.pref_dir, "ux0", "user", USER, "savedata"), self.layout.saves("psvita", self.id))

    # Launch
    def launch_file(self, target: Target) -> str:
        """A .vpk or .zip, or a dumped game folder, wherever below the download its param.sfo is."""
        if target.is_dir:
            try:
                names = sorted(os.listdir(target.path))
            except OSError:
                names = []
            for ext in ARCHIVES:
                for name in names:
                    if name.lower().endswith(ext) and os.path.isfile(os.path.join(target.path, name)):
                        return os.path.join(target.path, name)
            if _title_id(target.path):
                return target.path
        return launch_file(target)

    def command(self, rom: str, platform: str = "") -> Command:
        apps = os.path.join(self.pref_dir, "ux0", "app")
        return Command(["/bin/sh", "-c", INSTALL_OR_RUN, self.executable, apps, _title_id(rom), rom], self.env())
