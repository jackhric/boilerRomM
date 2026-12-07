import hashlib
import os

import pytest
from boilerromm.emulators import Layout, inifile, releases
from boilerromm.emulators.base import Firmware
from boilerromm.emulators.flycast import BOOT, TAG, Flycast
from boilerromm.games.install import Target

BUILD = b"\x7fELF" + b"f" * 5000
ASSET = "flycast-x86_64-2.7.AppImage"
ASSET_URL = f"https://github.com/flyinghead/flycast/releases/download/{TAG}/{ASSET}"


class FakeResponse:
    headers: dict = {}

    def __init__(self, status, body=None):
        self.status = status
        self._body = body
        self.content = self

    async def json(self):
        return self._body

    async def iter_chunked(self, n):
        for i in range(0, len(self._body), n):
            yield self._body[i:i + n]

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeGitHub:
    def __init__(self):
        self.calls = []

    def get(self, url, headers=None):
        self.calls.append(url)
        base = f"{releases.API}/repos/flyinghead/flycast/releases"
        if url in (f"{base}/tags/{TAG}", f"{base}/latest"):
            names = ("flycast-2.7.apk", "flycast-2.7.nro", "flycast-macOS-2.7.zip", "flycast-win64-2.7.zip", ASSET)
            return FakeResponse(200, {"tag_name": TAG, "name": "v2.7: Localization", "prerelease": False, "draft": False,
                                      "published_at": "2025-11-01T10:00:00Z",
                                      "assets": [{"name": n, "size": len(BUILD), "digest": "", "browser_download_url": ASSET_URL if n == ASSET else "x"}
                                                 for n in names]})
        if url == ASSET_URL:
            return FakeResponse(200, BUILD)
        return FakeResponse(404, {})


@pytest.fixture
def flycast(tmp_path):
    return Flycast(Layout(str(tmp_path)))


def write(path, content=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    return str(path)


async def test_install_takes_the_x86_64_appimage_and_writes_the_version(flycast):
    github = FakeGitHub()
    assert await flycast.install(github) == TAG
    assert github.calls[-1] == ASSET_URL
    assert os.access(flycast.executable, os.X_OK)
    assert flycast.version == TAG


def test_it_runs_dreamcast_games(flycast):
    assert flycast.platforms == ("dc",)


def test_prepare_points_flycast_at_the_shared_folders(flycast, tmp_path):
    flycast.prepare()
    assert flycast.cfg == str(tmp_path / "emulators" / "flycast" / "config" / "flycast" / "emu.cfg")
    assert inifile.read(flycast.cfg, "config", "Dreamcast.BiosPath") == str(tmp_path / "bios" / "dc")
    assert inifile.read(flycast.cfg, "config", "Dreamcast.VMUPath") == str(tmp_path / "saves" / "dc" / "flycast")
    assert inifile.read(flycast.cfg, "config", "Dreamcast.SavestatePath") == str(tmp_path / "states" / "dc" / "flycast")
    assert inifile.read(flycast.cfg, "config", "UploadCrashLogs") == "no"
    assert inifile.read(flycast.cfg, "config", "UseReios", "unset") == "unset"
    assert flycast.status()["configured"]


def test_prepare_again_keeps_the_users_settings_and_repoints_the_folders(flycast, tmp_path):
    flycast.prepare()
    inifile.update(flycast.cfg, {"config": {"UploadCrashLogs": "yes", "rend.Resolution": "960", "Dreamcast.VMUPath": "/old"},
                                 "window": {"width": "1280"}})
    flycast.prepare()
    assert inifile.read(flycast.cfg, "config", "UploadCrashLogs") == "yes"
    assert inifile.read(flycast.cfg, "config", "rend.Resolution") == "960"
    assert inifile.read(flycast.cfg, "window", "width") == "1280"
    assert inifile.read(flycast.cfg, "config", "Dreamcast.VMUPath") == str(tmp_path / "saves" / "dc" / "flycast")


def test_command_starts_the_game_fullscreen_in_its_own_folders(flycast):
    c = flycast.command("/roms/dc/Game (USA)/game.gdi")
    assert c.argv == [flycast.executable, "-config", "window:fullscreen=yes", "/roms/dc/Game (USA)/game.gdi"]
    assert c.env == {"XDG_CONFIG_HOME": flycast.config_dir, "XDG_DATA_HOME": flycast.data_dir, "XDG_CACHE_HOME": flycast.cache_dir}
    assert flycast.cfg.startswith(c.env["XDG_CONFIG_HOME"])


def test_a_single_file_game_is_launched_as_it_is(flycast, tmp_path):
    assert flycast.launch_file(Target(str(tmp_path / "Game.chd"), False)) == str(tmp_path / "Game.chd")


def test_a_game_folder_launches_its_gdi_or_cue_and_not_a_track(flycast, tmp_path):
    gdi = tmp_path / "Gdi"
    for name in ("track01.bin", "track02.raw", "track03.bin", "disc.gdi", "game.m3u"):
        write(gdi / name, b"x" * (5000 if name.startswith("track") else 10))
    assert flycast.launch_file(Target(str(gdi), True)) == str(gdi / "disc.gdi")
    cue = tmp_path / "Cue"
    write(cue / "Game (Track 1).bin", b"x" * 5000)
    write(cue / "Game.CUE")
    assert flycast.launch_file(Target(str(cue), True)) == str(cue / "Game.CUE")
    chd = tmp_path / "Chd"
    write(chd / "Game.chd", b"x" * 5000)
    write(chd / "notes.txt")
    assert flycast.launch_file(Target(str(chd), True)) == str(chd / "Game.chd")
    cdi = tmp_path / "Cdi"
    write(cdi / "Game.cdi", b"x" * 5000)
    assert flycast.launch_file(Target(str(cdi), True)) == str(cdi / "Game.cdi")
    assert flycast.launch_file(Target(str(tmp_path / "Empty"), True)) == str(tmp_path / "Empty")


def test_the_bios_is_optional_and_never_blocks_a_game(flycast):
    status = flycast.status()
    assert status["firmware"] and flycast.platform_ready("dc")
    assert status["bios"] == [{"platform": "dc", "folder": flycast.layout.bios("dc"), "found": [], "ready": False, "expects": "dc_boot.bin"}]
    assert status["firmware_label"] == ""


def test_a_bios_is_recognised_by_its_checksum_and_stored_under_the_name_flycast_reads(flycast, tmp_path):
    assert flycast.add_firmware(write(tmp_path / "in" / "other.bin", b"not a bios")) is None
    flycast.prepare()
    flycast.firmware = (Firmware(BOOT.platform, BOOT.name, hashlib.md5(b"my bios").hexdigest()),)
    added = flycast.add_firmware(write(tmp_path / "in" / "Dreamcast BIOS.bin", b"my bios"))
    assert added and added.name == "dc_boot.bin"
    assert open(tmp_path / "bios" / "dc" / "dc_boot.bin", "rb").read() == b"my bios"
    status = flycast.status()
    assert status["bios"][0]["ready"] and status["bios"][0]["found"] == ["dc_boot.bin"] and status["firmware_label"] == "dc_boot.bin"
    assert flycast.compatible({"file_name": "x.bin", "md5_hash": flycast.firmware[0].md5})
    assert not flycast.compatible({"file_name": "x.bin", "md5_hash": "0" * 32})


def test_remove_firmware_deletes_only_the_known_bios(flycast, tmp_path):
    flycast.firmware = (Firmware(BOOT.platform, BOOT.name, hashlib.md5(b"my bios").hexdigest()),)
    flycast.add_firmware(write(tmp_path / "in" / "a.bin", b"my bios"))
    other = write(tmp_path / "bios" / "dc" / "naomi.zip", b"other")
    flycast.remove_firmware()
    assert not os.path.exists(tmp_path / "bios" / "dc" / "dc_boot.bin") and os.path.exists(other)
    assert not flycast.bios_status()[0]["found"] and flycast.firmware_ready()


def test_the_declared_bios_is_the_one_retrodeck_lists():
    assert (BOOT.name, BOOT.md5) == ("dc_boot.bin", "e10c53c2f8b90bab96ead2d368858623")


def test_reset_and_uninstall_never_touch_saves_states_or_the_bios(flycast, tmp_path):
    flycast.prepare()
    inifile.update(flycast.cfg, {"config": {"rend.Resolution": "960"}})
    save = write(tmp_path / "saves" / "dc" / "flycast" / "game_vmu_save_A1.bin", b"vmu")
    state = write(tmp_path / "states" / "dc" / "flycast" / "game.state", b"state")
    bios = write(tmp_path / "bios" / "dc" / "dc_boot.bin", b"bios")
    flycast.reset_config()
    assert inifile.read(flycast.cfg, "config", "rend.Resolution") == ""
    flycast.uninstall(keep_settings=False)
    assert not os.path.exists(flycast.home)
    assert open(save, "rb").read() == b"vmu" and open(state, "rb").read() == b"state" and open(bios, "rb").read() == b"bios"
