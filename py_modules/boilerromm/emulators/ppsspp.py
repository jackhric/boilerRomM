"""PPSSPP (PlayStation Portable), run from the project's own AppImage."""
import os

from . import inifile
from .base import Command, Emulator, link_dir
from .releases import Source

TAG = "v1.20.4"


class Ppsspp(Emulator):
    year = 2004

    id = "ppsspp"
    name = "PPSSPP"
    system = "PlayStation Portable"
    platforms = ("psp",)
    source = Source("hrydgard/ppsspp", r"-anylinux-x86_64\.AppImage$", TAG)

    @property
    def memstick(self) -> str:
        # On Linux PPSSPP puts its memory stick in $XDG_CONFIG_HOME/ppsspp, settings and all.
        return os.path.join(self.config_dir, "ppsspp", "PSP")

    @property
    def ini(self) -> str:
        return os.path.join(self.memstick, "SYSTEM", "ppsspp.ini")

    def configure(self) -> None:
        # PPSSPP has no setting for either folder: they sit at fixed places in the memory stick.
        link_dir(os.path.join(self.memstick, "SAVEDATA"), self.layout.saves("psp", self.id))
        link_dir(os.path.join(self.memstick, "PPSSPP_STATE"), self.layout.states("psp", self.id))
        inifile.update(
            self.ini,
            defaults={"General": {
                "FirstRun": "False",
                "CheckForNewVersion": "False",
                "AskForExitConfirmationAfterSeconds": "0",
            }},
        )

    def env(self) -> dict[str, str]:
        # The AppImage's own launcher checks for updates, in a desktop dialog, unless told not to.
        return {**super().env(), "DISABLE_AUTO_UPDATES": "1"}

    def command(self, rom: str, platform: str = "") -> Command:
        return Command([self.executable, "--fullscreen", "--pause-menu-exit", rom], self.env())
