"""Flycast (Dreamcast), run from the project's own AppImage."""
import os
from typing import Any

from ..games.install import Target
from . import inifile
from .base import Command, Emulator, Firmware
from .releases import Source

# The config keys below are read by Option<> in core/cfg/option.cpp: check them when moving the tag.
TAG = "v2.7"

# File name and checksum as listed by RetroDECK's Flycast component. Flycast reads this name from its BIOS folders.
BOOT = Firmware("dc", "dc_boot.bin", "e10c53c2f8b90bab96ead2d368858623")

# Folder games hold a .gdi or .cue next to the track files; Flycast does not read .m3u, which the default would pick first.
LAUNCH_EXTENSIONS = (".gdi", ".cue", ".chd", ".cdi")


class Flycast(Emulator):
    year = 1998

    id = "flycast"
    name = "Flycast"
    system = "Dreamcast"
    platforms = ("dc",)
    source = Source("flyinghead/flycast", r"^flycast-x86_64.*\.AppImage$", TAG)
    firmware = (BOOT,)
    requires = "a Dreamcast BIOS, which is optional"
    files_optional = True

    @property
    def cfg(self) -> str:
        return os.path.join(self.config_dir, "flycast", "emu.cfg")

    def configure(self) -> None:
        # UseReios is left alone: while it is off Flycast boots the BIOS when there is one and its built-in HLE BIOS when not.
        inifile.update(
            self.cfg,
            values={"config": {
                "Dreamcast.BiosPath": self.layout.bios("dc"),
                "Dreamcast.VMUPath": self.layout.saves("dc", self.id),
                "Dreamcast.SavestatePath": self.layout.states("dc", self.id),
            }},
            defaults={"config": {"UploadCrashLogs": "no"}},
        )

    def launch_file(self, target: Target) -> str:
        if target.is_dir:
            try:
                names = sorted(os.listdir(target.path))
            except OSError:
                return super().launch_file(target)
            for ext in LAUNCH_EXTENSIONS:
                for name in names:
                    if name.lower().endswith(ext):
                        return os.path.join(target.path, name)
        return super().launch_file(target)

    # The BIOS only improves compatibility: every game starts without it.
    def firmware_ready(self) -> bool:
        return True

    def platform_ready(self, platform: str) -> bool:
        return True

    def bios_status(self) -> list[dict[str, Any]]:
        found = self.firmware_found()
        return [{"platform": "dc", "folder": self.layout.bios("dc"), "found": [f.name for f in found], "ready": bool(found),
                 "expects": self.expected_files("dc")}]

    def command(self, rom: str, platform: str = "") -> Command:
        # Flycast ignores everything after the game, and the game must come last.
        return Command([self.executable, "-config", "window:fullscreen=yes", rom], self.env())
