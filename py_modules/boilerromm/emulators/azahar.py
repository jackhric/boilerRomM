"""Azahar (Nintendo 3DS), run from the project's own AppImage."""
import os

from . import inifile
from .base import Command, Emulator, link_dir
from .releases import Source

TAG = "2126.2"

# SDL game controller indices, in Azahar's own xbox-layout auto-map (sdl_impl.cpp, xinput_to_3ds_mapping): the 3DS A
# button is the east face button. Azahar binds nothing but the keyboard until someone presses "Auto Map" in its dialog.
# maptype:all matches any controller, whatever its GUID, which is what Steam Input's virtual pad needs.
_PAD = "api:controller,engine:sdl,guid:0,maptype:all,port:0"
_BUTTONS = {
    "button_a": 1, "button_b": 0, "button_x": 3, "button_y": 2,
    "button_up": 11, "button_down": 12, "button_left": 13, "button_right": 14,
    "button_l": 9, "button_r": 10, "button_start": 6, "button_select": 4,
}
_TRIGGERS = {"button_zl": 4, "button_zr": 5}


def _quoted(value: str) -> str:
    # QSettings splits an unquoted value on commas and treats the rest of the characters below as syntax.
    return f'"{value}"' if any(c in value for c in ',;=') else value


def _controls() -> dict[str, str]:
    profile = "profiles\\1\\"
    out = {f"{profile}{name}": f'"{_PAD},button:{button}"' for name, button in _BUTTONS.items()}
    out |= {f"{profile}{name}": f'"{_PAD},axis:{axis},direction:+,threshold:0.5"' for name, axis in _TRIGGERS.items()}
    out[f"{profile}circle_pad"] = f'"{_PAD},axis_x:0,axis_y:1,deadzone:0.100000"'
    out[f"{profile}c_stick"] = f'"{_PAD},axis_x:2,axis_y:3,deadzone:0.100000"'
    out[f"{profile}input_maptype"] = "0"
    out["profiles\\size"] = "1"
    return out


class Azahar(Emulator):
    year = 2011

    id = "azahar"
    name = "Azahar"
    system = "Nintendo 3DS"
    platforms = ("3ds",)
    source = Source("azahar-emu/azahar", r"^azahar\.AppImage$", TAG)

    @property
    def user_dir(self) -> str:
        return os.path.join(self.data_dir, "azahar-emu")

    @property
    def ini(self) -> str:
        return os.path.join(self.config_dir, "azahar-emu", "qt-config.ini")

    def configure(self) -> None:
        nand, sdmc = (os.path.join(self.layout.saves("3ds", self.id), name) for name in ("nand", "sdmc"))
        for folder in (nand, sdmc):
            os.makedirs(folder, exist_ok=True)  # Azahar ignores a custom folder that does not exist
        # No setting for either folder. sysdata is where Azahar looks for aes_keys.txt, seeddb.bin and the like.
        link_dir(os.path.join(self.user_dir, "states"), self.layout.states("3ds", self.id))
        link_dir(os.path.join(self.user_dir, "sysdata"), self.layout.bios("3ds"))
        # QSettings reads a key as unset when its "\default" companion is true, so the paths carry a false one.
        inifile.update(
            self.ini,
            values={"Data%20Storage": {
                "use_custom_storage": "true", "use_custom_storage\\default": "false",
                "nand_directory": _quoted(nand), "nand_directory\\default": "false",
                "sdmc_directory": _quoted(sdmc), "sdmc_directory\\default": "false",
            }},
            defaults={
                "UI": {
                    "confirmClose": "false",
                    "saveStateWarning": "false",
                    "enable_discord_presence": "false",
                    "hideInactiveMouse": "true",
                },
                "Miscellaneous": {"check_for_update_on_start": "false"},
                # Large screen: the top screen big, the bottom one beside it, which fills a 16:9 display better than stacked ones.
                "Layout": {"layout_option": "2"},
                "Controls": _controls(),
            },
        )

    def command(self, rom: str, platform: str = "") -> Command:
        return Command([self.executable, "-f", rom], self.env())
