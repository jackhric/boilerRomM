import os

import pytest
from boilerromm.emulators import Layout, inifile, releases
from boilerromm.emulators.azahar import TAG, Azahar

BUILD = b"\x7fELF" + b"a" * 5000
ASSET_URL = f"https://github.com/azahar-emu/azahar/releases/download/{TAG}/azahar.AppImage"
ASSETS = ("azahar-android-vanilla-2126.2.apk", "azahar-libretro-linux-x86_64-2126.2.zip", "azahar-room-x86_64-2126.2.dockerimage",
          "azahar-macos-universal-2126.2.zip", "azahar-unified-source-2126.2.tar.xz", "azahar.AppImage")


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
        return {"tag_name": tag, "name": f"Azahar {tag}", "prerelease": False, "draft": False, "published_at": "2026-11-10T10:00:00Z",
                "assets": [{"name": name, "size": len(BUILD), "digest": "", "browser_download_url": ASSET_URL if name == "azahar.AppImage" else "x"}
                           for name in ASSETS]}

    def get(self, url, headers=None):
        self.calls.append(url)
        base = f"{releases.API}/repos/azahar-emu/azahar/releases"
        if url in (f"{base}/tags/{TAG}", f"{base}/latest"):
            return FakeResponse(200, self.release(TAG))
        if url == f"{base}?per_page=20":
            return FakeResponse(200, [self.release(TAG)])
        if url == ASSET_URL:
            return FakeResponse(200, BUILD)
        return FakeResponse(404, {})


@pytest.fixture
def azahar(tmp_path):
    return Azahar(Layout(str(tmp_path)))


def storage(azahar, key):
    return inifile.read(azahar.ini, "Data%20Storage", key)


async def test_install_takes_the_appimage_and_none_of_the_other_assets(azahar):
    github = FakeGitHub()
    assert await azahar.install(github) == TAG
    assert github.calls[-1] == ASSET_URL
    assert os.access(azahar.executable, os.X_OK)
    assert azahar.version == TAG and azahar.version_name == TAG
    with open(azahar.version_file, encoding="utf-8") as f:
        assert f.read() == f"{TAG}\n{TAG}"


async def test_the_tested_build_is_listed_first(azahar):
    listed = await azahar.versions(FakeGitHub())
    assert listed[0] == {"tag": TAG, "name": TAG, "prerelease": False, "published": "2026-11-10", "tested": True}


def test_it_needs_no_firmware(azahar):
    assert azahar.platforms == ("3ds",)
    assert azahar.firmware == () and azahar.firmware_ready()
    assert azahar.bios_status() == []
    assert azahar.status()["firmware"] is True


def test_prepare_keeps_the_config_inside_the_emulator_folder(azahar, tmp_path):
    azahar.prepare()
    assert azahar.ini == str(tmp_path / "emulators" / "azahar" / "config" / "azahar-emu" / "qt-config.ini")
    assert os.path.isfile(azahar.ini) and azahar.status()["configured"]
    assert azahar.user_dir == str(tmp_path / "emulators" / "azahar" / "data" / "azahar-emu")


def test_prepare_points_saves_and_states_at_the_shared_folders(azahar, tmp_path):
    azahar.prepare()
    saves = tmp_path / "saves" / "3ds" / "azahar"
    assert storage(azahar, "use_custom_storage") == "true" and storage(azahar, "use_custom_storage\\default") == "false"
    assert storage(azahar, "nand_directory") == str(saves / "nand") and storage(azahar, "nand_directory\\default") == "false"
    assert storage(azahar, "sdmc_directory") == str(saves / "sdmc") and storage(azahar, "sdmc_directory\\default") == "false"
    assert (saves / "nand").is_dir() and (saves / "sdmc").is_dir()
    assert os.path.realpath(os.path.join(azahar.user_dir, "states")) == str(tmp_path / "states" / "3ds" / "azahar")
    assert os.path.realpath(os.path.join(azahar.user_dir, "sysdata")) == str(tmp_path / "bios" / "3ds")


def test_prepare_writes_a_config_that_starts_without_dialogs(azahar):
    azahar.prepare()
    assert inifile.read(azahar.ini, "UI", "confirmClose") == "false"
    assert inifile.read(azahar.ini, "UI", "saveStateWarning") == "false"
    assert inifile.read(azahar.ini, "UI", "enable_discord_presence") == "false"
    assert inifile.read(azahar.ini, "Miscellaneous", "check_for_update_on_start") == "false"
    assert inifile.read(azahar.ini, "Layout", "layout_option") == "2"


def test_prepare_maps_a_standard_gamepad_for_any_controller(azahar):
    azahar.prepare()
    button = lambda name: inifile.read(azahar.ini, "Controls", f"profiles\\1\\{name}")  # noqa: E731
    assert button("button_a") == '"api:controller,engine:sdl,guid:0,maptype:all,port:0,button:1"'
    assert button("button_b").endswith("button:0\"")
    assert button("button_zl").endswith('axis:4,direction:+,threshold:0.5"')
    assert button("circle_pad").endswith('axis_x:0,axis_y:1,deadzone:0.100000"')
    assert button("c_stick").endswith('axis_x:2,axis_y:3,deadzone:0.100000"')
    assert inifile.read(azahar.ini, "Controls", "profiles\\size") == "1"
    assert inifile.read(azahar.ini, "Controls", "profiles\\1\\input_maptype") == "0"


def test_prepare_again_keeps_the_users_settings_and_repoints_the_folders(azahar, tmp_path):
    azahar.prepare()
    inifile.update(azahar.ini, {
        "UI": {"confirmClose": "true"},
        "Layout": {"layout_option": "1"},
        "Controls": {"profiles\\1\\button_a": "code:1,engine:keyboard"},
        "Renderer": {"resolution_factor": "3"},
        "Data%20Storage": {"nand_directory": "/old", "sdmc_directory\\default": "true"},
    })
    azahar.prepare()
    saves = tmp_path / "saves" / "3ds" / "azahar"
    assert inifile.read(azahar.ini, "UI", "confirmClose") == "true"
    assert inifile.read(azahar.ini, "Layout", "layout_option") == "1"
    assert inifile.read(azahar.ini, "Controls", "profiles\\1\\button_a") == "code:1,engine:keyboard"
    assert inifile.read(azahar.ini, "Renderer", "resolution_factor") == "3"
    assert storage(azahar, "nand_directory") == str(saves / "nand")
    assert storage(azahar, "sdmc_directory\\default") == "false"


def test_a_path_with_a_comma_is_quoted_for_qsettings(tmp_path):
    azahar = Azahar(Layout(str(tmp_path / "a,b")))
    azahar.prepare()
    assert storage(azahar, "nand_directory") == f'"{tmp_path / "a,b" / "saves" / "3ds" / "azahar" / "nand"}"'


def test_folders_azahar_already_filled_are_left_where_they_work(azahar, tmp_path):
    sysdata = tmp_path / "emulators" / "azahar" / "data" / "azahar-emu" / "sysdata"
    sysdata.mkdir(parents=True)
    (sysdata / "aes_keys.txt").write_text("keys")
    azahar.prepare()
    assert not sysdata.is_symlink() and (sysdata / "aes_keys.txt").is_file()


def test_command_starts_the_game_fullscreen_without_the_game_list(azahar):
    c = azahar.command("/roms/3ds/Game Name.3ds")
    assert c.argv == [azahar.executable, "-f", "/roms/3ds/Game Name.3ds"]
    assert c.env == {"XDG_CONFIG_HOME": azahar.config_dir, "XDG_DATA_HOME": azahar.data_dir, "XDG_CACHE_HOME": azahar.cache_dir}


def test_reset_and_uninstall_never_touch_saves_or_states(azahar, tmp_path):
    azahar.prepare()
    inifile.update(azahar.ini, {"Layout": {"layout_option": "1"}})
    (tmp_path / "saves" / "3ds" / "azahar" / "sdmc" / "title.sav").write_bytes(b"save")
    (tmp_path / "states" / "3ds" / "azahar" / "00040000.01.cst").write_bytes(b"state")
    azahar.reset_config()
    assert inifile.read(azahar.ini, "Layout", "layout_option") == "2"
    azahar.uninstall(keep_settings=False)
    assert not os.path.exists(azahar.home)
    assert (tmp_path / "saves" / "3ds" / "azahar" / "sdmc" / "title.sav").read_bytes() == b"save"
    assert (tmp_path / "states" / "3ds" / "azahar" / "00040000.01.cst").read_bytes() == b"state"
