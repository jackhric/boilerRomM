import time

import pytest
from boilerromm.emulators import github, releases
from boilerromm.emulators.releases import Api, RateLimited, Source

SOURCE = Source("owner/emu", r"\.AppImage$", "v1")
BASE = f"{releases.API}/repos/owner/emu/releases"
BUILD = b"\x7fELF build"
RELEASE = {"tag_name": "v1", "prerelease": False, "published_at": "2026-01-01T00:00:00Z", "body": "notes", "uploader": "dropped",
           "assets": [{"name": "emu.AppImage", "size": len(BUILD), "digest": None, "browser_download_url": "https://dl/emu", "uploader": {}}]}


class Response:
    def __init__(self, status, body=None, headers=None):
        self.status, self._body, self.headers = status, body, headers or {}
        self.content = self

    async def json(self):
        return self._body

    async def iter_chunked(self, n):
        yield self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class GitHub:
    """Answers by URL; `limited` makes every API request a used-up hourly limit."""

    def __init__(self, release=RELEASE, limited=False):
        self.release, self.limited, self.calls = release, limited, []

    def get(self, url, headers=None):
        self.calls.append((url, dict(headers or {})))
        if url == "https://dl/emu":
            return Response(200, BUILD)
        if self.limited:
            return Response(403, {}, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(time.time() + 1800)})
        if (headers or {}).get("If-None-Match") == '"e1"':
            return Response(304)
        if url in (f"{BASE}/tags/v1", f"{BASE}/latest"):
            return Response(200, self.release, {"ETag": '"e1"'})
        if url.startswith(f"{BASE}?per_page="):
            return Response(200, [self.release], {"ETag": '"e1"'})
        return Response(404, {})


async def test_an_answer_is_kept_on_disk_slimmed_and_asked_again_only_once_old(tmp_path):
    releases.api = Api(str(tmp_path / "github.json"))
    gh = GitHub()
    assert (await releases.find(gh, SOURCE)).url == "https://dl/emu"
    assert len(gh.calls) == 1
    # A restart reads what was kept: nothing is asked within FRESH seconds.
    releases.api = Api(str(tmp_path / "github.json"))
    kept = await releases.release(gh, SOURCE)
    assert len(gh.calls) == 1 and "uploader" not in kept and "uploader" not in kept["assets"][0]
    # Once old, the question carries the ETag and a 304 keeps the answer.
    releases.api._cache()[f"{BASE}/tags/v1"]["at"] = 0
    await releases.release(gh, SOURCE)
    assert gh.calls[-1][1]["If-None-Match"] == '"e1"' and len(gh.calls) == 2


async def test_a_release_already_listed_installs_without_asking_for_it(tmp_path):
    gh = GitHub()
    await releases.versions(gh, SOURCE)
    asked = len(gh.calls)
    await releases.fetch(gh, SOURCE, "v1", str(tmp_path / "emu"))
    assert [u for u, _ in gh.calls[asked:]] == ["https://dl/emu"]


async def test_a_used_up_limit_says_when_it_resets_and_serves_what_was_kept(tmp_path):
    gh = GitHub(limited=True)
    with pytest.raises(RateLimited, match="Try again after"):
        await releases.versions(gh, SOURCE)
    assert releases.api.limited
    asked = len(gh.calls)
    with pytest.raises(RateLimited):
        await releases.find(gh, SOURCE)
    assert len(gh.calls) == asked, "nothing is asked until the limit resets"

    releases.api = Api()
    await releases.versions(GitHub(), SOURCE)
    for kept in releases.api._cache().values():
        kept["at"] = 0
    limited = GitHub(limited=True)
    assert [v.tag for v in await releases.versions(limited, SOURCE)] == ["v1"]
    await releases.fetch(limited, SOURCE, "v1", str(tmp_path / "emu"))
    assert (tmp_path / "emu").read_bytes() == BUILD


async def test_a_kept_release_that_no_longer_matches_is_looked_up_again(tmp_path):
    uploading = GitHub(release={**RELEASE, "assets": []})
    await releases.versions(uploading, SOURCE)
    uploading.release = RELEASE
    await releases.fetch(uploading, SOURCE, "v1", str(tmp_path / "emu"))
    assert (tmp_path / "emu").read_bytes() == BUILD


async def test_the_token_is_sent_and_a_rejected_one_is_dropped():
    rejected = []

    class Revoked(GitHub):
        def get(self, url, headers=None):
            if (headers or {}).get("Authorization"):
                self.calls.append((url, dict(headers)))
                return Response(401, {})
            return super().get(url, headers)

    releases.api = Api(token="t0k", on_rejected=lambda: rejected.append(True))
    gh = Revoked()
    await releases.release(gh, SOURCE)
    assert gh.calls[0][1]["Authorization"] == "Bearer t0k" and "Authorization" not in gh.calls[1][1]
    assert rejected == [True] and releases.api.token == ""


class DeviceFlow:
    def __init__(self, answers):
        self.answers, self.posts = answers, []

    def __call__(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def post(self, url, data=None, headers=None):
        self.posts.append((url, data))
        if url == github.DEVICE_CODE_URL:
            return Response(200, {"device_code": "dc", "user_code": "ABCD-1234", "verification_uri": "https://github.com/login/device",
                                  "expires_in": 900, "interval": 0})
        return Response(200, self.answers.pop(0))

    def get(self, url, headers=None):
        assert headers["Authorization"] == "Bearer gho_x"
        return Response(200, {"login": "someone"})


async def test_signing_in_shows_the_code_then_saves_the_token(monkeypatch):
    monkeypatch.setattr(github, "CLIENT_ID", "client")
    monkeypatch.setattr(github, "POLL_MIN", 0)
    flow = DeviceFlow([{"error": "authorization_pending"}, {"error": "slow_down", "interval": 0}, {"access_token": "gho_x"}])
    saved = []

    async def on_token(token, user):
        saved.append((token, user))

    signin = github.GitHubSignin(flow, lambda: None, on_token)
    await signin.start()
    assert signin.state.status == "waiting" and signin.state.user_code == "ABCD-1234"
    assert signin.state.verification_url == "https://github.com/login/device"
    await signin._task
    assert saved == [("gho_x", "someone")] and signin.state.status == "approved"
    assert flow.posts[-1][1]["grant_type"] == github.GRANT


@pytest.mark.parametrize("error, status", [("access_denied", "denied"), ("expired_token", "expired"), ("device_flow_disabled", "error")])
async def test_a_sign_in_that_ends_without_a_token_says_why(monkeypatch, error, status):
    monkeypatch.setattr(github, "CLIENT_ID", "client")
    monkeypatch.setattr(github, "POLL_MIN", 0)

    async def on_token(token, user):
        raise AssertionError

    signin = github.GitHubSignin(DeviceFlow([{"error": error}]), lambda: None, on_token)
    await signin.start()
    await signin._task
    assert signin.state.status == status


async def test_without_a_client_id_signing_in_says_so(monkeypatch):
    monkeypatch.setattr(github, "CLIENT_ID", "")
    signin = github.GitHubSignin(DeviceFlow([]), lambda: None, None)
    await signin.start()
    assert signin.state.status == "error" and "cannot sign in" in signin.state.error
