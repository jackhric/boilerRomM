import io
import os
import re
import tomllib
import zipfile

import pytest
from boilerromm.emulators import Layout, releases
from boilerromm.emulators.melonds import FIRMWARE, JOYSTICK, TAG, MelonDs

APPIMAGE = b"\x7fELF" + b"m" * 5000
ASSET = "melonDS-1.1-appimage-x86_64.zip"
ASSET_URL = f"https://github.com/melonDS-emu/melonDS/releases/download/{TAG}/{ASSET}"


def zipped(*members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members:
            z.writestr(name, data)
    return buf.getvalue()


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
    def __init__(self, archive):
        self.archive = archive
        self.calls = []

    def release(self):
        names = ("melonDS-1.1-appimage-aarch64.zip", "melonDS-1.1-ubuntu-x86_64.zip", ASSET, "melonDS-1.1-windows-x86_64.zip")
        return {"tag_name": TAG, "name": "melonDS 1.1", "prerelease": False, "draft": False, "published_at": "2025-08-01T00:00:00Z",
                "assets": [{"name": name, "size": len(self.archive), "digest": "",
                            "browser_download_url": ASSET_URL if name == ASSET else "https://x/" + name} for name in names]}

    def get(self, url, headers=None):
        self.calls.append(url)
        base = f"{releases.API}/repos/melonDS-emu/melonDS/releases"
        if url in (f"{base}/tags/{TAG}", f"{base}/latest"):
            return FakeResponse(200, self.release())
        if url == ASSET_URL:
            return FakeResponse(200, self.archive)
        return FakeResponse(404, {})


@pytest.fixture
def melonds(tmp_path):
    return MelonDs(Layout(str(tmp_path)))


def write(path, content=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    return str(path)


def config(melonds):
    with open(melonds.toml, "rb") as f:
        return tomllib.load(f)


def put_firmware(melonds, *names):
    for name in names:
        write(os.path.join(melonds.layout.bios("nds"), name), b"dump")


def test_the_build_is_the_pinned_x86_64_appimage_zip():
    assert MelonDs.source.repo == "melonDS-emu/melonDS" and MelonDs.source.tag == TAG == "1.1"
    assert re.search(MelonDs.source.asset, ASSET)
    for other in ("melonDS-1.1-appimage-aarch64.zip", "melonDS-1.1-ubuntu-x86_64.zip", "melonDS-1.1-windows-x86_64.zip"):
        assert not re.search(MelonDs.source.asset, other)


async def test_install_unpacks_the_appimage_from_the_zip(melonds):
    github = FakeGitHub(zipped(("melonDS-1.1-x86_64.AppImage", APPIMAGE), ("README", b"x")))
    assert await melonds.install(github) == TAG
    assert github.calls[-1] == ASSET_URL
    with open(melonds.executable, "rb") as f:
        assert f.read() == APPIMAGE
    assert os.access(melonds.executable, os.X_OK)
    assert melonds.version == TAG == melonds.version_name
    assert sorted(os.listdir(melonds.home)) == ["melonds.AppImage", "version"]


async def test_install_refuses_a_zip_without_an_appimage_and_leaves_nothing(melonds):
    with pytest.raises(releases.ReleaseError, match="no AppImage"):
        await melonds.install(FakeGitHub(zipped(("melonDS", b"x"))))
    assert melonds.version == "" and not os.path.exists(melonds.executable)
    assert os.listdir(melonds.home) == []


async def test_install_refuses_a_damaged_zip(melonds):
    with pytest.raises(releases.ReleaseError, match="damaged"):
        await melonds.install(FakeGitHub(b"not a zip"))
    assert melonds.version == ""


def test_prepare_points_melonds_at_the_plugins_folders(melonds, tmp_path):
    melonds.prepare()
    assert melonds.toml == str(tmp_path / "emulators" / "melonds" / "config" / "melonDS" / "melonDS.toml")
    c = config(melonds)
    assert c["Instance0"]["SaveFilePath"] == str(tmp_path / "saves" / "nds" / "melonds")
    assert c["Instance0"]["SavestatePath"] == str(tmp_path / "states" / "nds" / "melonds")
    bios = tmp_path / "bios" / "nds"
    assert c["DS"] == {"BIOS9Path": str(bios / "bios9.bin"), "BIOS7Path": str(bios / "bios7.bin"), "FirmwarePath": str(bios / "firmware.bin")}
    assert melonds.status()["configured"]


def test_prepare_maps_a_gamepad_and_hides_the_cursor(melonds):
    melonds.prepare()
    c = config(melonds)
    assert c["Instance0"]["JoystickID"] == 0
    assert c["Instance0"]["Joystick"] == JOYSTICK
    assert c["Mouse"]["Hide"] is True


def test_prepare_keeps_the_users_settings_and_repoints_the_folders(melonds, tmp_path):
    melonds.prepare()
    with open(melonds.toml, "a", encoding="utf-8") as f:
        f.write('\n[Instance0.Window0]\nScreenLayout = 2\n\n[3D]\nRenderer = 1\n')
    text = open(melonds.toml, encoding="utf-8").read()
    text = text.replace("A = 1\n", "A = 9\n").replace("Hide = true", "Hide = false")
    text = text.replace(str(tmp_path / "saves"), "/old/saves")
    write(melonds.toml, text.encode())
    melonds.prepare()
    c = config(melonds)
    assert c["Instance0"]["SaveFilePath"] == str(tmp_path / "saves" / "nds" / "melonds")
    assert c["Instance0"]["Joystick"]["A"] == 9 and c["Instance0"]["Joystick"]["B"] == 0
    assert c["Mouse"]["Hide"] is False
    assert c["Instance0"]["Window0"] == {"ScreenLayout": 2} and c["3D"] == {"Renderer": 1}


def test_prepare_fills_in_keys_melonds_left_out_of_a_section_it_wrote(melonds):
    write(melonds.toml, b'LimitFPS = true\n\n[Instance0]\nJoystickID = 1\n\n[Instance0.Joystick]\nA = -1\n\n[DS]\n\n[Mouse]\nHideSeconds = 5\n')
    melonds.prepare()
    c = config(melonds)
    assert c["LimitFPS"] is True and c["Instance0"]["JoystickID"] == 1
    assert c["Instance0"]["Joystick"]["A"] == -1 and c["Instance0"]["Joystick"]["B"] == 0
    assert c["Mouse"] == {"HideSeconds": 5, "Hide": True} and "BIOS9Path" in c["DS"]


def test_a_second_prepare_changes_nothing(melonds):
    melonds.prepare()
    first = open(melonds.toml, encoding="utf-8").read()
    melonds.prepare()
    assert open(melonds.toml, encoding="utf-8").read() == first


def test_paths_with_quotes_and_backslashes_stay_valid_toml(tmp_path):
    odd = MelonDs(Layout(str(tmp_path / 'we"ird\\dir')))
    odd.prepare()
    assert config(odd)["Instance0"]["SaveFilePath"] == odd.layout.saves("nds", "melonds")


def test_it_runs_without_a_bios_and_says_so(melonds):
    assert melonds.firmware_ready() and melonds.firmware_installed
    assert melonds.requires == "a DS BIOS and firmware (optional)"
    assert melonds.expected_files("nds") == "bios7.bin, bios9.bin, firmware.bin"
    assert melonds.firmware_set and melonds.bios_platforms() == ("nds",)
    melonds.prepare()
    assert config(melonds)["Emu"]["ExternalBIOSEnable"] is False
    assert not melonds.platform_ready("nds")
    assert melonds.status()["bios"][0]["ready"] is False and melonds.status()["firmware"]


def test_the_real_bios_is_used_once_all_three_files_are_there(melonds):
    put_firmware(melonds, "bios7.bin", "bios9.bin")
    melonds.prepare()
    assert config(melonds)["Emu"]["ExternalBIOSEnable"] is False
    put_firmware(melonds, "firmware.bin")
    melonds.prepare()
    assert config(melonds)["Emu"]["ExternalBIOSEnable"] is True
    os.unlink(os.path.join(melonds.layout.bios("nds"), "bios7.bin"))
    melonds.prepare()
    assert config(melonds)["Emu"]["ExternalBIOSEnable"] is False


def test_firmware_is_recognised_by_checksum(melonds, tmp_path):
    assert [f.name for f in melonds.firmware] == ["bios7.bin", "bios9.bin", "firmware.bin"]
    assert all(re.fullmatch(r"[0-9a-f]{32}", f.md5) for f in melonds.firmware)
    other = write(tmp_path / "in" / "something.bin", b"not a dump")
    assert melonds.add_firmware(other) is None
    assert melonds.compatible({"file_name": "x.bin", "md5_hash": FIRMWARE.md5})
    assert not melonds.compatible({"file_name": "x.bin", "md5_hash": "0" * 32})


def test_command_boots_the_game_fullscreen_without_the_game_list(melonds):
    c = melonds.command("/roms/nds/Game [USA].nds", "nds")
    assert c.argv == [melonds.executable, "--fullscreen", "--", "/roms/nds/Game [USA].nds"]
    assert c.env == {"XDG_CONFIG_HOME": melonds.config_dir, "XDG_DATA_HOME": melonds.data_dir, "XDG_CACHE_HOME": melonds.cache_dir}
