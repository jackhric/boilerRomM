import os

import pytest
from boilerromm.emulators import Layout, inifile, releases
from boilerromm.emulators.ppsspp import TAG, Ppsspp

BUILD = b"\x7fELF" + b"p" * 5000
ASSET = f"PPSSPP-{TAG}-anylinux-x86_64.AppImage"
ASSET_URL = f"https://github.com/hrydgard/ppsspp/releases/download/{TAG}/{ASSET}"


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

    def release(self, tag):
        names = (f"PPSSPP-{TAG}-anylinux-aarch64.AppImage", ASSET + ".zsync", ASSET)
        return {"tag_name": tag, "name": tag, "prerelease": False, "draft": False,
                "published_at": "2026-10-01T12:00:00Z",
                "assets": [{"name": name, "size": len(BUILD), "digest": "", "browser_download_url": ASSET_URL if name == ASSET else "x"}
                           for name in names]}

    def get(self, url, headers=None):
        self.calls.append(url)
        base = f"{releases.API}/repos/hrydgard/ppsspp/releases"
        if url in (f"{base}/tags/{TAG}", f"{base}/latest"):
            return FakeResponse(200, self.release(TAG))
        if url == ASSET_URL:
            return FakeResponse(200, BUILD)
        return FakeResponse(404, {})


@pytest.fixture
def ppsspp(tmp_path):
    return Ppsspp(Layout(str(tmp_path)))


async def test_install_takes_the_x86_appimage_and_writes_the_version(ppsspp):
    github = FakeGitHub()
    assert await ppsspp.install(github) == TAG
    assert github.calls[-1] == ASSET_URL
    assert os.access(ppsspp.executable, os.X_OK)
    assert ppsspp.version == TAG and ppsspp.version_name == TAG


def test_it_needs_no_firmware(ppsspp):
    assert ppsspp.platforms == ("psp",)
    assert ppsspp.firmware == () and ppsspp.firmware_ready() and ppsspp.bios_platforms() == ()


def test_prepare_keeps_everything_in_its_config_folder_and_asks_nothing(ppsspp):
    ppsspp.prepare()
    assert ppsspp.ini == os.path.join(ppsspp.config_dir, "ppsspp", "PSP", "SYSTEM", "ppsspp.ini")
    assert inifile.read(ppsspp.ini, "General", "FirstRun") == "False"
    assert inifile.read(ppsspp.ini, "General", "CheckForNewVersion") == "False"
    assert inifile.read(ppsspp.ini, "General", "AskForExitConfirmationAfterSeconds") == "0"
    assert ppsspp.status()["configured"]


def test_prepare_sends_saves_and_states_to_the_shared_folders(ppsspp, tmp_path):
    ppsspp.prepare()
    stick = os.path.join(ppsspp.config_dir, "ppsspp", "PSP")
    assert os.path.realpath(os.path.join(stick, "SAVEDATA")) == str(tmp_path / "saves" / "psp" / "ppsspp")
    assert os.path.realpath(os.path.join(stick, "PPSSPP_STATE")) == str(tmp_path / "states" / "psp" / "ppsspp")


def test_prepare_again_keeps_the_users_settings_and_repoints_the_folders(ppsspp, tmp_path):
    ppsspp.prepare()
    inifile.update(ppsspp.ini, {"General": {"CheckForNewVersion": "True"}, "Graphics": {"InternalResolution": "3"}})
    saves = os.path.join(ppsspp.memstick, "SAVEDATA")
    os.unlink(saves)
    os.symlink("/somewhere/else", saves)
    ppsspp.prepare()
    assert inifile.read(ppsspp.ini, "General", "CheckForNewVersion") == "True"
    assert inifile.read(ppsspp.ini, "Graphics", "InternalResolution") == "3"
    assert os.readlink(saves) == str(tmp_path / "saves" / "psp" / "ppsspp")


def test_a_save_folder_ppsspp_already_filled_is_left_as_it_is(ppsspp):
    saves = os.path.join(ppsspp.memstick, "SAVEDATA")
    os.makedirs(os.path.join(saves, "ULUS10001"))
    ppsspp.prepare()
    assert not os.path.islink(saves) and os.path.isdir(os.path.join(saves, "ULUS10001"))


def test_command_boots_the_game_fullscreen_and_exits_with_it(ppsspp):
    c = ppsspp.command("/roms/psp/Game.iso", "psp")
    assert c.argv == [ppsspp.executable, "--fullscreen", "--pause-menu-exit", "/roms/psp/Game.iso"]
    assert c.env == {"XDG_CONFIG_HOME": ppsspp.config_dir, "XDG_DATA_HOME": ppsspp.data_dir, "XDG_CACHE_HOME": ppsspp.cache_dir,
                     "DISABLE_AUTO_UPDATES": "1"}
