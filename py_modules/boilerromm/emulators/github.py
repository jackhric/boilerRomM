"""Signing in to GitHub with its device flow: the device shows a code, the user enters it at github.com/login/device
(the QR code opens that page) and we poll for the token. Signed in, build lookups count against the user's own limit of
5,000 an hour instead of the 60 GitHub allows a device that is not."""
import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import Any

from .progress import Session
from .releases import API, HEADERS

# boilerRomM's OAuth app on GitHub, with Device Flow enabled. A client id is public: the device flow has no secret.
CLIENT_ID: str = "Ov23libIrRPpjqnSCB4u"
DEVICE_CODE_URL = "https://github.com/login/device/code"
TOKEN_URL = "https://github.com/login/oauth/access_token"
POLL_MIN = 1  # seconds between asks, whatever GitHub says
GRANT = "urn:ietf:params:oauth:grant-type:device_code"
JSON = {"Accept": "application/json", "User-Agent": HEADERS["User-Agent"]}


@dataclass
class SigninState:
    status: str = "idle"  # idle | waiting | approved | expired | denied | error
    user_code: str = ""
    verification_url: str = ""
    expires_at: float = 0
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


async def _post(session: Any, url: str, form: dict[str, str]) -> dict[str, Any]:  # noqa: ANN401
    async with session.post(url, data=form, headers=JSON) as r:
        if r.status != 200:
            raise RuntimeError(f"GitHub answered {r.status}")
        return await r.json()


async def username(session: Session, token: str) -> str:
    async with session.get(f"{API}/user", headers={**HEADERS, "Authorization": f"Bearer {token}"}) as r:
        return str((await r.json()).get("login") or "") if r.status == 200 else ""


class GitHubSignin:
    def __init__(self, session_factory: Callable[[], Any], on_change: Callable[[], None],
                 on_token: Callable[[str, str], Awaitable[None]]) -> None:
        self._session, self._on_change, self._on_token = session_factory, on_change, on_token
        self.state = SigninState()
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        await self.cancel()
        if not CLIENT_ID:
            self._set(SigninState(status="error", error="This build of boilerRomM cannot sign in to GitHub"))
            return
        try:
            async with self._session() as session:
                init = await _post(session, DEVICE_CODE_URL, {"client_id": CLIENT_ID, "scope": ""})
        except Exception as e:
            self._set(SigninState(status="error", error=f"Could not reach GitHub: {e}"))
            return
        if "device_code" not in init:
            self._set(SigninState(status="error", error=str(init.get("error_description") or init.get("error") or "GitHub refused")))
            return
        self._set(SigninState(status="waiting", user_code=init["user_code"], verification_url=init["verification_uri"],
                              expires_at=time.time() + int(init["expires_in"])))
        self._task = asyncio.create_task(self._poll(init["device_code"], max(int(init.get("interval", 5)), POLL_MIN)))

    async def cancel(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        self._task = None
        if self.state.status == "waiting":
            self._set(SigninState())

    def _set(self, state: SigninState) -> None:
        self.state = state
        self._on_change()

    async def _poll(self, device_code: str, interval: int) -> None:
        form = {"client_id": CLIENT_ID, "device_code": device_code, "grant_type": GRANT}
        while True:
            await asyncio.sleep(interval)
            try:
                async with self._session() as session:
                    answer = await _post(session, TOKEN_URL, form)
                    token = str(answer.get("access_token") or "")
                    user = await username(session, token) if token else ""
            except Exception as e:  # a network blip: keep asking until the code runs out
                if time.time() > self.state.expires_at:
                    self._set(SigninState(status="error", error=str(e)))
                    return
                continue
            if token:
                await self._on_token(token, user)
                self._set(SigninState(status="approved"))
                return
            error = answer.get("error")
            if error == "authorization_pending":
                continue
            if error == "slow_down":
                interval = int(answer["interval"]) if "interval" in answer else interval + 5
                continue
            self._set(SigninState(status="denied" if error == "access_denied" else "expired" if error == "expired_token" else "error",
                                  error="" if error in ("access_denied", "expired_token") else str(answer.get("error_description") or error)))
            return
