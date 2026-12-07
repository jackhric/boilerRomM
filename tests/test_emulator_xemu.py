import os
import re
import tomllib

import pytest
from boilerromm.emulators import Layout, releases
from boilerromm.emulators.xemu import BIOS, BOOT_ROM, HDD, MCPX, TAG, Xemu, update_toml

BUILD = b"\x7fELF" + b"x" * 5000
ASSET = "xemu-0.8.139-x86_64.AppImage"
ASSET_URL = f"https://github.com/xemu-project/xemu/releases/download/{TAG}/{ASSET}"
DISK = b"QFI\xfb" + b"\x00" * 100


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

    def release(self):
        names = ("xemu-0.8.139-dbg-x86_64.AppImage", "xemu-0.8.139-aarch64.AppImage", "xemu-macos-universal-release.zip", "xemu-win-x86_64-release.zip",
                 ASSET)
        return {"tag_name": TAG, "name": "v0.8.139", "prerelease": False, "draft": False, "published_at": "2026-10-01T00:00:00Z",
                "assets": [{"name": n, "size": len(BUILD), "digest": "", "browser_download_url": ASSET_URL if n == ASSET else "https://x/" + n}
                           for n in names]}

    def get(self, url, headers=None):
        self.calls.append(url)
        base = f"{releases.API}/repos/xemu-project/xemu/releases"
        if url in (f"{base}/tags/{TAG}", f"{base}/latest"):
            return FakeResponse(200, self.release())
        if url == ASSET_URL:
            return FakeResponse(200, BUILD)
        return FakeResponse(404, {})


def rom(name):
    return (name.encode() * 40)[:512]


def write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    return str(path)


@pytest.fixture
def xemu(tmp_path):
    return Xemu(Layout(str(tmp_path)))


@pytest.fixture
def known(monkeypatch):
    images = {BOOT_ROM.name: (rom("mcpx"), BOOT_ROM.md5), BIOS[0].name: (rom("c4627"), BIOS[0].md5), BIOS[1].name: (rom("c103"), BIOS[1].md5)}
    by_content = {content: md5 for content, md5 in images.values()}
    lookup = lambda p: by_content.get(open(p, "rb").read(), "other")  # noqa: E731
    monkeypatch.setattr("boilerromm.emulators.xemu.md5_of", lookup)
    return {name: content for name, (content, _) in images.items()}


def test_the_build_is_the_plain_x86_64_appimage_of_a_pinned_release():
    names = ["xemu-0.8.139-dbg-x86_64.AppImage", "xemu-0.8.139-aarch64.AppImage", "xemu-0.8.139-dbg-aarch64.AppImage",
             "xemu-0.8.139-x86_64.AppImage.zsync", "xemu-win-x86_64-release.zip", "xemu-0.9.0-x86_64.AppImage"]
    assert [n for n in names if re.search(Xemu.source.asset, n)] == ["xemu-0.9.0-x86_64.AppImage"]
    assert re.search(Xemu.source.asset, ASSET)
    assert Xemu.source.repo == "xemu-project/xemu" and Xemu.source.tag == TAG


async def test_install_takes_the_x86_64_build_and_writes_the_version(xemu):
    github = FakeGitHub()
    assert await xemu.install(github) == TAG
    assert github.calls[-1] == ASSET_URL
    assert os.access(xemu.executable, os.X_OK)
    assert xemu.version == TAG


def test_it_runs_the_xbox(xemu):
    assert (xemu.id, xemu.platforms, xemu.year, xemu.firmware_set) == ("xemu", ("xbox",), 2001, True)


def test_prepare_points_every_file_at_our_folders(xemu, tmp_path):
    write(str(tmp_path / "bios" / "xbox" / HDD), DISK)
    xemu.prepare()
    assert xemu.toml == str(tmp_path / "emulators" / "xemu" / "config" / "xemu.toml")
    with open(xemu.toml, "rb") as f:
        config = tomllib.load(f)
    saves = tmp_path / "saves" / "xbox" / "xemu"
    assert config["sys"]["files"] == {
        "bootrom_path": str(tmp_path / "bios" / "xbox" / MCPX),
        "flashrom_path": str(tmp_path / "bios" / "xbox" / BIOS[0].name),
        "hdd_path": str(saves / HDD),
        "eeprom_path": str(saves / "xbox_eeprom.bin"),
    }
    assert config["general"]["show_welcome"] is False
    assert config["general"]["updates"]["check"] is False
    assert config["display"]["window"]["fullscreen_on_startup"] is True
    assert xemu.status()["configured"]


def test_the_files_xemu_is_pointed_at_are_found_whatever_they_are_called(xemu, known, tmp_path):
    write(str(tmp_path / "bios" / "xbox" / "a.bin"), known[MCPX])
    write(str(tmp_path / "bios" / "xbox" / "b.bin"), known[BIOS[1].name])
    xemu.prepare()
    with open(xemu.toml, "rb") as f:
        files = tomllib.load(f)["sys"]["files"]
    assert files["bootrom_path"] == str(tmp_path / "bios" / "xbox" / "a.bin")
    assert files["flashrom_path"] == str(tmp_path / "bios" / "xbox" / "b.bin")


def test_prepare_again_keeps_the_users_settings_and_repoints_the_files(xemu, tmp_path):
    xemu.prepare()
    with open(xemu.toml, encoding="utf-8") as f:
        text = f.read()
    text = text.replace("check = false", "check = true").replace("fullscreen_on_startup = true", "fullscreen_on_startup = false")
    text = text.replace("hdd_path = ", "hdd_path = '/old' # ").replace("[display.window]", "[display.window]\nvsync = false")
    text += "\n[display]\nrenderer = 'VULKAN'\n\n[input.bindings]\nport1 = 'guid'\n\n[[input.gamepad_mappings]]\ngamepad_id = 'x'\n"
    with open(xemu.toml, "w", encoding="utf-8") as f:
        f.write(text)
    xemu.prepare()
    with open(xemu.toml, "rb") as f:
        config = tomllib.load(f)
    assert config["general"]["updates"]["check"] is True
    assert config["display"]["window"] == {"fullscreen_on_startup": False, "vsync": False}
    assert config["display"]["renderer"] == "VULKAN"
    assert config["input"]["bindings"]["port1"] == "guid"
    assert config["input"]["gamepad_mappings"] == [{"gamepad_id": "x"}]
    assert config["sys"]["files"]["hdd_path"] == str(tmp_path / "saves" / "xbox" / "xemu" / HDD)


def test_update_toml_escapes_paths_and_replaces_a_file_it_cannot_read(tmp_path):
    path = str(tmp_path / "x.toml")
    with open(path, "w", encoding="utf-8") as f:
        f.write("[general\nbroken")
    update_toml(path, values={"sys.files": {"hdd_path": 'C:\\a "b"'}})
    with open(path, "rb") as f:
        assert tomllib.load(f) == {"sys": {"files": {"hdd_path": 'C:\\a "b"'}}}


def test_command_boots_the_game_fullscreen_from_our_config(xemu):
    c = xemu.command("/roms/xbox/-odd name.iso")
    assert c.argv == [xemu.executable, "-config_path", xemu.toml, "-full-screen", "-dvd_path", "/roms/xbox/-odd name.iso"]
    assert c.env == {"XDG_CONFIG_HOME": xemu.config_dir, "XDG_DATA_HOME": xemu.data_dir, "XDG_CACHE_HOME": xemu.cache_dir}
    assert xemu.toml.startswith(xemu.config_dir)


def test_ready_needs_the_boot_rom_a_bios_and_a_disk_image(xemu, known, tmp_path):
    bios = tmp_path / "bios" / "xbox"
    status = xemu.status()
    assert not status["firmware"] and status["requires"] == "a boot ROM, a BIOS and a hard disk image"
    assert status["blocked_platforms"] == ["xbox"]
    assert xemu.firmware_label() == ""
    write(str(bios / "mcpx_1.0.bin"), known[MCPX])
    write(str(bios / "x.bin"), b"not a bios")
    assert not xemu.firmware_ready() and xemu.firmware_label() == "1 of 3 files"
    write(str(bios / "Complex.bin"), known[BIOS[0].name])
    assert not xemu.firmware_ready()
    write(str(bios / HDD), DISK)
    assert xemu.firmware_ready() and xemu.platform_ready("xbox")
    assert [f.name for f in xemu.firmware_found()] == [MCPX, BIOS[0].name, HDD]
    assert xemu.firmware_label() == BIOS[0].name
    assert xemu.bios_status()[0]["expects"] == f"{MCPX}, {BIOS[0].name}, {HDD}"
    write(xemu.executable, BUILD)
    write(xemu.version_file, TAG.encode())
    assert xemu.status()["ready"] and xemu.status()["blocked_platforms"] == []


def test_either_bios_will_do_and_the_disk_may_already_be_the_working_one(xemu, known, tmp_path):
    write(str(tmp_path / "bios" / "xbox" / MCPX), known[MCPX])
    write(str(tmp_path / "bios" / "xbox" / "c.bin"), known[BIOS[1].name])
    assert not xemu.firmware_ready()
    write(xemu.disk, DISK)
    assert xemu.firmware_ready() and xemu.firmware_label() == BIOS[1].name


def test_a_file_is_a_candidate_by_checksum_or_for_the_disk_by_name(xemu):
    assert xemu.compatible({"file_name": "x.bin", "md5_hash": BOOT_ROM.md5.upper()})
    assert xemu.compatible({"file_name": "x.bin", "md5_hash": BIOS[1].md5})
    assert not xemu.compatible({"file_name": "x.bin", "md5_hash": "0" * 32})
    assert xemu.compatible({"file_name": HDD, "md5_hash": "0" * 32})
    assert xemu.compatible({"file_name": "Complex_4627.bin"})
    assert not xemu.compatible({"file_name": "game.iso"})


def test_add_firmware_takes_a_known_rom_or_a_qcow2_disk_and_nothing_else(xemu, known, tmp_path):
    assert xemu.add_firmware(write(str(tmp_path / "in" / "wrong.bin"), b"nope")) is None
    assert xemu.add_firmware(write(str(tmp_path / "in" / "disk.bin"), b"not qcow2")) is None
    assert xemu.add_firmware(write(str(tmp_path / "in" / "any name.bin"), known[BIOS[0].name])).name == BIOS[0].name
    assert xemu.add_firmware(write(str(tmp_path / "in" / "some disk.qcow2"), DISK)).name == HDD
    assert (tmp_path / "bios" / "xbox" / BIOS[0].name).read_bytes() == known[BIOS[0].name]
    assert (tmp_path / "bios" / "xbox" / HDD).read_bytes() == DISK


def test_the_disk_is_copied_once_and_never_replaced(xemu, tmp_path):
    source = write(str(tmp_path / "bios" / "xbox" / HDD), DISK)
    xemu.prepare()
    assert open(xemu.disk, "rb").read() == DISK
    played = DISK + b"a save"
    write(xemu.disk, played)
    write(source, DISK + b"a newer download")
    xemu.prepare()
    assert open(xemu.disk, "rb").read() == played
    assert not os.path.exists(xemu.disk + ".part")


def test_removing_firmware_leaves_the_disk_and_the_eeprom(xemu, known, tmp_path):
    bios = tmp_path / "bios" / "xbox"
    write(str(bios / MCPX), known[MCPX])
    write(str(bios / "bios.bin"), known[BIOS[0].name])
    write(str(bios / "notes.txt"), b"mine")
    write(str(bios / HDD), DISK)
    xemu.prepare()
    write(xemu.eeprom, b"eeprom")
    xemu.remove_firmware()
    assert sorted(os.listdir(bios)) == ["notes.txt", HDD]
    assert os.path.isfile(xemu.disk) and os.path.isfile(xemu.eeprom)
    assert not xemu.firmware_ready()


def test_uninstall_keeps_saves_the_disk_and_the_eeprom(xemu, tmp_path):
    write(str(tmp_path / "bios" / "xbox" / HDD), DISK)
    xemu.prepare()
    write(xemu.eeprom, b"eeprom")
    xemu.uninstall(keep_settings=False)
    assert not os.path.exists(xemu.home)
    assert os.path.isfile(xemu.disk) and os.path.isfile(xemu.eeprom)


def test_the_files_page_names_each_piece_and_removes_one_file_at_a_time(xemu, known, tmp_path, monkeypatch):
    import boilerromm.emulators.xemu as module
    monkeypatch.setattr("boilerromm.emulators.base.md5_of", module.md5_of)
    bios = tmp_path / "bios" / "xbox"
    write(str(bios / MCPX), known[MCPX])
    write(str(bios / "Complex.bin"), known[BIOS[0].name])
    write(str(bios / "x.bin"), b"not a bios")
    needs = {r["label"]: (r["ready"], r["found"]) for r in xemu.requirements()}
    assert needs == {"Boot ROM": (True, MCPX), "BIOS": (True, BIOS[0].name), "Hard disk image": (False, "")}
    assert [f["name"] for f in xemu.device_files()] == ["Complex.bin", MCPX]
    xemu.remove_device_file("xbox", "Complex.bin")
    xemu.remove_device_file("xbox", "x.bin")
    assert [f["name"] for f in xemu.device_files()] == [MCPX]
    assert (bios / "x.bin").exists() and not xemu.requirements()[1]["ready"]
