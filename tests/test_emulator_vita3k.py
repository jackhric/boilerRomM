import json
import os
import re
import struct
import subprocess
import zipfile

import pytest
from boilerromm.emulators import Layout, releases
from boilerromm.emulators.vita3k import FONT_PUP, INSTALL_OR_RUN, MAIN_PUP, PUP_MAGIC, TAG, Vita3k, _title_id, _update_yaml
from boilerromm.games.install import Target

BUILD = b"\x7fELF" + b"v" * 5000
ASSET = "Vita3K-x86_64.AppImage"
ASSET_URL = f"https://github.com/Vita3K/Vita3K/releases/download/{TAG}/{ASSET}"
PUP = PUP_MAGIC + b"\0\0\0 a firmware update"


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
        names = ("android-latest.apk", "Vita3K-aarch64.AppImage", "Vita3K-aarch64.AppImage.zsync", ASSET + ".zsync", ASSET)
        return {"tag_name": TAG, "name": "Automatic CI builds", "prerelease": False, "draft": False, "published_at": "2026-11-17T23:11:42Z",
                "body": "Corresponding commit: 685b80a6acc93b9014b702c753d3698ec5287b24\nVita3K Build: 4377",
                "assets": [{"name": name, "size": len(BUILD), "digest": "", "browser_download_url": ASSET_URL if name == ASSET else "x"}
                           for name in names]}

    def get(self, url, headers=None):
        self.calls.append(url)
        base = f"{releases.API}/repos/Vita3K/Vita3K/releases"
        if url in (f"{base}/tags/{TAG}", f"{base}/latest"):
            return FakeResponse(200, self.release())
        if url == ASSET_URL:
            return FakeResponse(200, BUILD)
        return FakeResponse(404, {})


@pytest.fixture
def vita3k(tmp_path):
    return Vita3k(Layout(str(tmp_path)))


def write(path, content=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    return str(path)


def sfo(**entries):
    keys = b"".join(k.encode() + b"\0" for k in entries)
    index, values, key_at = b"", b"", 0
    for key, value in entries.items():
        data = value.encode() + b"\0"
        index += struct.pack("<HHIII", key_at, 0x0204, len(data), len(data), len(values))
        values += data
        key_at += len(key) + 1
    key_table = 20 + len(index)
    return b"\0PSF" + struct.pack("<IIII", 0x101, key_table, key_table + len(keys), len(entries)) + index + keys + values


def vpk(path, title_id="PCSE00001", category="gd", prefix=""):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(prefix + "sce_sys/param.sfo", sfo(CATEGORY=category, TITLE_ID=title_id, TITLE="A Game"))
        z.writestr(prefix + "eboot.bin", b"x" * 100)
    return str(path)


def config(vita3k):
    with open(vita3k.config, encoding="utf-8") as f:
        return f.read().splitlines()


def fill(path):
    write(os.path.join(path, "file"), b"x")


async def test_install_takes_the_x86_build_from_the_rolling_release_and_names_it_by_its_build_number(vita3k):
    github = FakeGitHub()
    assert await vita3k.install(github) == TAG
    assert github.calls[-1] == ASSET_URL
    assert os.access(vita3k.executable, os.X_OK)
    assert vita3k.version == TAG and vita3k.version_name == "Build 4377"
    assert await vita3k.versions(github) == [{"tag": TAG, "name": "Build 4377", "prerelease": False, "published": "2026-11-17", "tested": True}]


def test_only_the_x86_64_appimage_matches_the_asset():
    assert Vita3k.source.repo == "Vita3K/Vita3K" and Vita3k.source.tag == "continuous"
    assert re.search(Vita3k.source.asset, "Vita3K-x86_64.AppImage")
    for name in ("Vita3K-x86_64.AppImage.zsync", "Vita3K-aarch64.AppImage", "Vita3K-aarch64.AppImage.zsync", "ubuntu-latest.zip"):
        assert not re.search(Vita3k.source.asset, name)


def test_configure_points_the_pref_path_at_the_data_folder_and_skips_the_dialogs(vita3k, tmp_path):
    vita3k.prepare()
    pref = tmp_path / "emulators" / "vita3k" / "data" / "Vita3K" / "Vita3K"
    lines = config(vita3k)
    assert vita3k.config == str(tmp_path / "emulators" / "vita3k" / "config" / "Vita3K" / "config.yml")
    assert f"pref-path: {json.dumps(str(pref))}" in lines
    for line in ("initial-setup: true", "show-welcome: false", "check-for-updates-mode: 0", "boot-apps-full-screen: true"):
        assert line in lines
    assert pref.is_dir() and vita3k.status()["configured"]


def test_saves_land_in_the_shared_folder(vita3k, tmp_path):
    vita3k.prepare()
    savedata = tmp_path / "emulators" / "vita3k" / "data" / "Vita3K" / "Vita3K" / "ux0" / "user" / "00" / "savedata"
    assert os.readlink(savedata) == str(tmp_path / "saves" / "psvita" / "vita3k")
    (savedata / "PCSE00001").mkdir()
    assert (tmp_path / "saves" / "psvita" / "vita3k" / "PCSE00001").is_dir()


def test_configure_again_keeps_the_users_settings_and_repoints_the_folder(vita3k, tmp_path):
    vita3k.prepare()
    # As Vita3K writes it back: one document, its own keys, a list under a key.
    with open(vita3k.config, "w", encoding="utf-8") as f:
        f.write('---\npref-path: /somewhere/else\nshow-welcome: true\nbackend-renderer: OpenGL\nresolution-multiplier: 2\n'
                'discord-rich-presence: true\ncontroller-binds:\n  - 10\n  - 11\nlle-modules: []\n...\n')
    vita3k.prepare()
    lines = config(vita3k)
    assert lines[0] == "---" and lines[-1] == "..."
    assert f"pref-path: {json.dumps(vita3k.pref_dir)}" in lines and len([line for line in lines if line.startswith("pref-path:")]) == 1
    assert "show-welcome: false" in lines and "initial-setup: true" in lines
    assert "backend-renderer: OpenGL" in lines and "resolution-multiplier: 2" in lines
    assert "discord-rich-presence: true" in lines
    assert lines[lines.index("controller-binds:") + 1:][:3] == ["  - 10", "  - 11", "lle-modules: []"]
    assert lines.index("initial-setup: true") < lines.index("...")


def test_defaults_are_only_written_when_the_key_is_missing(tmp_path):
    path = str(tmp_path / "config.yml")
    _update_yaml(path, {"a": 1}, {"b": False, "c": "x y"})
    _update_yaml(path, {"a": 2}, {"b": True, "c": "other"})
    with open(path, encoding="utf-8") as f:
        assert f.read().splitlines() == ["b: false", 'c: "x y"', "a: 2"]


def test_a_save_folder_vita3k_already_filled_is_left_as_it_is(vita3k):
    savedata = os.path.join(vita3k.pref_dir, "ux0", "user", "00", "savedata")
    write(os.path.join(savedata, "PCSE00001", "SAVE.bin"), b"mine")
    vita3k.prepare()
    assert not os.path.islink(savedata) and os.path.isfile(os.path.join(savedata, "PCSE00001", "SAVE.bin"))


def test_reset_config_leaves_saves_and_installed_firmware(vita3k, tmp_path):
    vita3k.prepare()
    fill(os.path.join(vita3k.pref_dir, "vs0"))
    save = write(tmp_path / "saves" / "psvita" / "vita3k" / "PCSE00001" / "SAVE.bin", b"save")
    _update_yaml(vita3k.config, {"show-welcome": True}, {})
    vita3k.reset_config()
    assert "show-welcome: false" in config(vita3k)
    assert os.path.exists(save) and vita3k.firmware_installed
    assert os.path.exists(os.path.join(vita3k.pref_dir, "ux0", "user", "00", "savedata", "PCSE00001", "SAVE.bin"))


def test_title_id_of_a_vpk_a_zip_in_a_folder_and_a_dump(tmp_path):
    assert _title_id(vpk(tmp_path / "game.vpk")) == "PCSE00001"
    assert _title_id(vpk(tmp_path / "game.ZIP", "PCSB00002", prefix="Game/")) == "PCSB00002"
    assert _title_id(vpk(tmp_path / "patch.vpk", category="gp")) == ""
    assert _title_id(write(tmp_path / "broken.vpk", b"not a zip")) == ""
    assert _title_id(str(tmp_path / "missing.vpk")) == ""
    write(tmp_path / "Dump" / "sce_sys" / "param.sfo", sfo(CATEGORY="gd", TITLE_ID="PCSG00003"))
    assert _title_id(str(tmp_path / "Dump")) == "PCSG00003"
    write(tmp_path / "Two" / "A" / "sce_sys" / "param.sfo", sfo(CATEGORY="gd", TITLE_ID="PCSG00004"))
    write(tmp_path / "Two" / "B" / "sce_sys" / "param.sfo", sfo(CATEGORY="gd", TITLE_ID="PCSG00005"))
    assert _title_id(str(tmp_path / "Two")) == ""


def test_launch_file_is_the_package_or_the_dumped_folder(vita3k, tmp_path):
    assert vita3k.launch_file(Target(str(tmp_path / "game.vpk"), False)) == str(tmp_path / "game.vpk")

    packed = tmp_path / "Packed Game"
    write(packed / "notes.txt", b"x" * 500)
    vpk(packed / "game.vpk")
    assert vita3k.launch_file(Target(str(packed), True)) == str(packed / "game.vpk")

    dump = tmp_path / "Dumped Game"
    write(dump / "PCSG00003" / "sce_sys" / "param.sfo", sfo(CATEGORY="gd", TITLE_ID="PCSG00003"))
    write(dump / "PCSG00003" / "eboot.bin", b"x" * 500)
    assert vita3k.launch_file(Target(str(dump), True)) == str(dump)

    other = tmp_path / "Other"
    write(other / "a.bin", b"x")
    write(other / "b.bin", b"x" * 50)
    assert vita3k.launch_file(Target(str(other), True)) == str(other / "b.bin")


def test_command_installs_and_runs_a_game_through_the_sdl_frontend(vita3k, tmp_path):
    game = vpk(tmp_path / "game.vpk")
    c = vita3k.command(game, "psvita")
    apps = os.path.join(vita3k.pref_dir, "ux0", "app")
    assert c.argv == ["/bin/sh", "-c", INSTALL_OR_RUN, vita3k.executable, apps, "PCSE00001", game]
    assert c.env == {"XDG_CONFIG_HOME": vita3k.config_dir, "XDG_DATA_HOME": vita3k.data_dir, "XDG_CACHE_HOME": vita3k.cache_dir}
    assert vita3k.config.startswith(c.env["XDG_CONFIG_HOME"]) and vita3k.pref_dir.startswith(c.env["XDG_DATA_HOME"])


def test_an_installed_game_is_run_by_title_id_and_a_new_one_is_given_to_vita3k(vita3k, tmp_path):
    game = vpk(tmp_path / "game.vpk")
    log = tmp_path / "calls"
    os.makedirs(vita3k.home)
    with open(vita3k.executable, "w") as f:
        f.write(f'#!/bin/sh\necho "$@" >> "{log}"\n')
    os.chmod(vita3k.executable, 0o755)
    c = vita3k.command(game)
    subprocess.run(c.argv, check=True)
    os.makedirs(os.path.join(vita3k.pref_dir, "ux0", "app", "PCSE00001"))
    subprocess.run(c.argv, check=True)
    assert log.read_text().splitlines() == [f"--frontend sdl --fullscreen {game}", "--frontend sdl --fullscreen -r PCSE00001"]

    log.unlink()
    unknown = vita3k.command(write(tmp_path / "unknown.zip", b"nothing"))
    assert unknown.argv[5] == ""
    subprocess.run(unknown.argv, check=True)
    subprocess.run(unknown.argv, check=True)
    assert log.read_text().splitlines() == [f"--frontend sdl --fullscreen {tmp_path / 'unknown.zip'}"] * 2


def test_firmware_is_the_pups_in_the_bios_folder_or_firmware_already_installed(vita3k):
    assert not vita3k.firmware_ready() and not vita3k.status()["firmware"] and vita3k.firmware_label() == ""
    write(os.path.join(vita3k.layout.bios("psvita"), "readme.txt"), b"not a firmware")
    assert vita3k.firmware_found() == [] and not vita3k.firmware_ready()
    write(os.path.join(vita3k.layout.bios("psvita"), FONT_PUP), PUP)
    write(os.path.join(vita3k.layout.bios("psvita"), MAIN_PUP), PUP)
    assert [f.name for f in vita3k.firmware_found()] == [MAIN_PUP, FONT_PUP]
    assert vita3k.firmware_ready() and not vita3k.firmware_installed
    assert vita3k.firmware_label() == f"{MAIN_PUP}, {FONT_PUP}"
    vita3k.remove_firmware()
    fill(os.path.join(vita3k.pref_dir, "vs0"))
    assert vita3k.firmware_ready() and vita3k.firmware_installed and vita3k.status()["firmware"]
    assert vita3k.firmware_label() == "PS Vita firmware"
    assert vita3k.expected_files("psvita") == f"{MAIN_PUP}, {FONT_PUP}"


def test_compatible_files_are_pups(vita3k):
    assert vita3k.compatible({"file_name": "PSVUPDAT.PUP"}) and vita3k.compatible({"file_name": "psp2updat.pup", "md5_hash": "abc"})
    assert not vita3k.compatible({"file_name": "firmware.zip"})


def test_add_firmware_takes_only_a_pup_and_names_it_by_what_it_is(vita3k, tmp_path):
    assert vita3k.add_firmware(write(tmp_path / "in" / "bios.bin", b"something else")) is None
    assert vita3k.add_firmware(str(tmp_path / "in" / "missing.pup")) is None
    assert vita3k.add_firmware(write(tmp_path / "in" / "psvupdat.pup", PUP)).name == MAIN_PUP
    assert vita3k.add_firmware(write(tmp_path / "in" / "PSP2UPDAT (font package).PUP", PUP)).name == FONT_PUP
    assert vita3k.add_firmware(write(tmp_path / "in" / "other.pup", PUP)).name == "other.pup"
    assert (tmp_path / "bios" / "psvita" / MAIN_PUP).read_bytes() == PUP
    assert vita3k.firmware_ready()


async def test_the_firmware_is_unpacked_by_vita3k_itself_once_per_pup_and_checked_on_disk(tmp_path):
    vita3k = Vita3k(Layout(str(tmp_path)))
    os.makedirs(vita3k.home)
    for path in (vita3k.executable, vita3k.version_file):
        with open(path, "w") as f:
            f.write("1")
    ran = []

    async def run(*args, timeout):
        ran.append(args)
        return 0

    vita3k.run = run
    await vita3k.install_firmware()
    assert ran == []  # no PUP, nothing to install

    for name in (FONT_PUP, MAIN_PUP):
        pup = tmp_path / name
        pup.write_bytes(PUP)
        vita3k.add_firmware(str(pup))
    bios = vita3k.layout.bios("psvita")
    with pytest.raises(RuntimeError, match="could not install"):
        await vita3k.install_firmware()  # Vita3K exits cleanly but left nothing
    assert ran == [("--firmware", os.path.join(bios, MAIN_PUP)), ("--firmware", os.path.join(bios, FONT_PUP))]
    assert os.path.isfile(os.path.join(vita3k.config)) and f"pref-path: {json.dumps(vita3k.pref_dir)}" in config(vita3k)

    async def installs(*args, timeout):
        ran.append(args)
        fill(os.path.join(vita3k.pref_dir, "vs0"))
        return 0

    ran.clear()
    vita3k.run = installs
    await vita3k.install_firmware()
    assert vita3k.firmware_installed and len(ran) == 2
    await vita3k.install_firmware()
    assert len(ran) == 2  # both recorded as installed: not run again

    write(os.path.join(bios, "later.PUP"), PUP)
    await vita3k.install_firmware()
    assert ran[2] == ("--firmware", os.path.join(bios, "later.PUP")) and len(ran) == 3

    async def fails(*args, timeout):
        return 134

    vita3k.run = fails
    write(os.path.join(bios, "broken.PUP"), PUP + b"x")
    with pytest.raises(RuntimeError, match="broken.PUP"):
        await vita3k.install_firmware()


def test_remove_firmware_clears_the_pups_and_what_they_installed_but_not_the_games(vita3k):
    write(os.path.join(vita3k.layout.bios("psvita"), MAIN_PUP), PUP)
    write(os.path.join(vita3k.layout.bios("psvita"), "notes.txt"), b"mine")
    for folder in ("vs0", "sa0", "os0"):
        fill(os.path.join(vita3k.pref_dir, folder))
    game = write(os.path.join(vita3k.pref_dir, "ux0", "app", "PCSE00001", "eboot.bin"), b"x")
    write(vita3k.firmware_record, b"[]")
    vita3k.remove_firmware()
    assert not vita3k.firmware_installed and vita3k.firmware_found() == []
    assert not os.path.exists(os.path.join(vita3k.pref_dir, "sa0")) and not os.path.exists(vita3k.firmware_record)
    assert os.path.exists(game) and os.path.exists(os.path.join(vita3k.layout.bios("psvita"), "notes.txt"))
