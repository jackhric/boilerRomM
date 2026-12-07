from .azahar import Azahar
from .base import Command, Emulator, Firmware, Layout
from .cemu import Cemu
from .dolphin import Dolphin
from .flycast import Flycast
from .kyty import Kyty
from .lichii import Lichii
from .melonds import MelonDs
from .pcsx2 import Pcsx2
from .ppsspp import Ppsspp
from .retroarch import RetroArch
from .rpcs3 import Rpcs3
from .shadps4 import ShadPs4
from .vita3k import Vita3k
from .xemu import Xemu
from .xenia import Xenia

# Oldest system first: the order they are listed and installed in.
ALL: tuple[type[Emulator], ...] = tuple(sorted(
    (RetroArch, Flycast, Pcsx2, Dolphin, Xemu, MelonDs, Ppsspp, Xenia, Rpcs3, Azahar, Vita3k, Cemu, ShadPs4, Lichii, Kyty),
    key=lambda e: e.year))


def for_platform(platform: str, layout: Layout) -> Emulator | None:
    """The emulator that runs a RomM platform's games; None when boilerRomM has none for it."""
    for cls in ALL:
        if platform in cls.platforms:
            return cls(layout)
    return None


__all__ = ["ALL", "Azahar", "Cemu", "Command", "Dolphin", "Emulator", "Firmware", "Flycast", "Kyty", "Layout", "Lichii", "MelonDs", "Pcsx2", "Ppsspp", "RetroArch",
           "Rpcs3", "ShadPs4", "Vita3k", "Xemu", "Xenia", "for_platform"]
