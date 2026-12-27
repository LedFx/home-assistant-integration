"""A Home Assistant in a container, with this integration, on the network of a LedFx."""

import asyncio
from http import HTTPStatus
import json
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any

from aiohttp import ClientSession

from ..with_ledfx.real_ledfx import run

Json = Any

IMAGE = "ghcr.io/home-assistant/home-assistant"
BROKER_IMAGE = "eclipse-mosquitto:2"
INTEGRATION = Path(__file__).parents[2] / "custom_components" / "ledfx"
_START_SECONDS = 180
_USER = {"username": "test", "password": "only-for-tests"}


class RealHomeAssistant:
    """Home Assistant, used as its own page uses it."""

    def __init__(self, folder: Path, version: str, network: str) -> None:
        """Make its container, and one for an MQTT broker beside it."""
        self.name = f"{network}-home-assistant"
        self.broker = f"{network}-broker"
        self._folder = folder
        self._network = network
        self._token = ""
        self.session: ClientSession | None = None  # while a test runs
        (folder / "custom_components").mkdir()
        shutil.copytree(INTEGRATION, folder / "custom_components" / "ledfx")
        (folder / "configuration.yaml").write_text("default_config:\n")
        broker = "printf 'listener 1883\\nallow_anonymous true\\n' > /tmp/m.conf"
        run(
            *("docker", "run", "--detach", "--name", self.broker),
            *("--network", network, "--entrypoint", "sh", BROKER_IMAGE),
            *("-c", f"{broker}; exec mosquitto -c /tmp/m.conf"),
        )
        run(
            *("docker", "run", "--detach", "--name", self.name, "--network", network),
            *("--volume", f"{folder}:/config", "--env", "TZ=Etc/UTC"),
            f"{IMAGE}:{version}",
        )
        self._wait("api/onboarding")

    def _wait(self, path: str) -> None:
        address = "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"
        self.host = run("docker", "inspect", "--format", address, self.name)
        self.url = f"http://{self.host}:8123"
        look = ["curl", "--silent", "--fail", "--max-time", "2"]
        look.append(f"{self.url}/{path}")
        end = time.monotonic() + _START_SECONDS
        while subprocess.run(look, capture_output=True, check=False).returncode:  # noqa: S603
            if time.monotonic() > end:
                raise TimeoutError(
                    f"Home Assistant did not start:\n{self.log()[-3000:]}"
                )
            time.sleep(0.3)

    def restart(self) -> None:
        """Restart it, and wait until it answers."""
        # With time to save: Docker's 10 seconds are too few after the first start.
        run("docker", "restart", "--time", "90", self.name)
        self._wait("manifest.json")  # its page's, as nobody is new there any more

    def log(self) -> str:
        """Return its log."""
        said = subprocess.run(  # noqa: S603
            ["docker", "logs", self.name],  # noqa: S607
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
        return said.stdout

    def remove(self) -> None:
        """Take away the containers and their files."""
        run("docker", "rm", "--force", "--volumes", self.name, self.broker)
        # Home Assistant runs as root, and so its files are root's.
        run(
            *("docker", "run", "--rm", "--network", "none"),
            *("--volume", f"{self._folder}:/config", "--entrypoint", "find"),
            *(BROKER_IMAGE, "/config", "-mindepth", "1", "-delete"),
        )
        shutil.rmtree(self._folder, ignore_errors=True)

    async def has_started(self) -> None:
        """Wait until it runs all it has. Its page answers long before."""
        async with asyncio.timeout(_START_SECONDS):
            while (await self.ask("GET", "config"))["state"] != "RUNNING":
                await asyncio.sleep(0.3)

    async def sign_in(self) -> None:
        """Do what the first visit to its page asks for, once."""
        assert self.session
        if self._token:
            return
        client = f"{self.url}/"
        user = {"client_id": client, "name": "Test", "language": "en", **_USER}
        async with self.session.post(
            f"{self.url}/api/onboarding/users", json=user
        ) as response:
            code = (await response.json())["auth_code"]
        form = {"grant_type": "authorization_code", "code": code, "client_id": client}
        async with self.session.post(f"{self.url}/auth/token", data=form) as response:
            self._token = (await response.json())["access_token"]
        for step in ("core_config", "analytics"):
            await self.ask("POST", f"onboarding/{step}", {})
        where = {"client_id": client, "redirect_uri": client}
        await self.ask("POST", "onboarding/integration", where)

    async def ask(self, method: str, path: str, body: Json = None) -> Json:
        """Use its REST API."""
        assert self.session
        headers = {"Authorization": f"Bearer {self._token}"}
        async with self.session.request(
            method, f"{self.url}/api/{path}", json=body, headers=headers
        ) as response:
            text = await response.text()
        assert response.status != HTTPStatus.UNAUTHORIZED, "It forgot its user"
        return json.loads(text) if response.content_type.endswith("json") else text

    async def say(self, kind: str, **message: Json) -> Json:
        """Use its websocket, which has more. Return the whole answer."""
        assert self.session
        async with self.session.ws_connect(
            f"{self.url}/api/websocket", max_msg_size=0
        ) as socket:
            await socket.receive_json()
            await socket.send_json({"type": "auth", "access_token": self._token})
            await socket.receive_json()
            await socket.send_json({"id": 1, "type": kind, **message})
            return await socket.receive_json()

    async def act(self, action: str, entity_id: str, **data: Json) -> Json:
        """Run an action, such as light.turn_on. Return the whole answer."""
        domain, _, service = action.partition(".")
        return await self.say(
            "call_service",
            domain=domain,
            service=service,
            service_data={"entity_id": entity_id, **data},
        )

    async def states(self) -> dict[str, Json]:
        """Return the state of each entity."""
        return {each["entity_id"]: each for each in await self.ask("GET", "states")}

    async def state(self, entity_id: str) -> str | None:
        """Return a state, or None without that entity."""
        state: str | None = (await self.ask("GET", f"states/{entity_id}")).get("state")
        return state

    async def start_flow(self, domain: str, **start: Json) -> Json:
        """Open the form that adds an integration, or the one of an entry."""
        body = {"handler": domain, **start}
        return await self.ask("POST", "config/config_entries/flow", body)

    async def fill_in(self, flow: Json, **form: Json) -> Json:
        """Send a form."""
        path = f"config/config_entries/flow/{flow['flow_id']}"
        return await self.ask("POST", path, form)

    async def entries(self, domain: str) -> list[str]:
        """Return the ids of the entries of an integration."""
        entries = await self.ask("GET", f"config/config_entries/entry?domain={domain}")
        return [entry["entry_id"] for entry in entries]
