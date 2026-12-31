"""Starts a LedFx for the tests: from an image, or from a checkout.

It never reaches anything real. A container is on a Docker network without a way out.
A checkout only starts where the network has nothing but this computer itself, which
scripts/try-ledfx sees to. It hears no microphone either.
"""

from collections.abc import Sequence
import contextlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from typing import Any, override
from uuid import uuid4

from aiohttp import ClientSession, WSMsgType

Json = Any

_START_SECONDS = 90
_STOP_SECONDS = 15


class RealLedFxError(Exception):
    """LedFx can't be started, or refused what a test needs."""


def run(*command: str, given: str | None = None) -> str:
    """Run a program, and return what it says."""
    done = subprocess.run(
        command, input=given, capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise RealLedFxError(f"{' '.join(command[:3])}: {done.stderr or done.stdout}")
    return done.stdout.strip()


class RealLedFx:
    """A LedFx with a config folder of its own."""

    host: str
    port: int

    def __init__(self, folder: Path) -> None:
        """Keep the folder for its config."""
        self.config = folder
        self.session: ClientSession | None = None  # while a test runs

    def start(self) -> None:
        """Start it, and wait until it answers."""
        self._start()
        # By another program, as tests may not open connections before they run.
        url = f"http://{self.host}:{self.port}/api/v2/system"
        end = time.monotonic() + _START_SECONDS
        while time.monotonic() < end and self.is_running():
            look = ["curl", "--silent", "--fail", "--max-time", "2", url]
            if not subprocess.run(look, capture_output=True, check=False).returncode:
                return
            time.sleep(0.1)
        said = self.log()[-3000:]
        self.stop()
        raise RealLedFxError(f"LedFx did not start. It said:\n{said}")

    def _start(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        """Stop it, as somebody would."""
        raise NotImplementedError

    def is_running(self) -> bool:
        """Return whether its process is there."""
        raise NotImplementedError

    def log(self) -> str:
        """Return what it said since its last start."""
        raise NotImplementedError

    def exchange_settings(self, new: str) -> str:
        """Write its config.json while it is stopped, and return the one before."""
        config = self.config / "config.json"
        old = config.read_text()
        config.write_text(new)
        return old

    def _python_beside_it(self) -> list[str]:
        """Return the command for LedFx's Python, on the same computer as LedFx."""
        raise NotImplementedError

    def run_beside(self, script: Path, *arguments: str) -> None:
        """Start a script that ends by itself, and wait until it says a line."""
        with script.open("rb") as code:
            process = subprocess.Popen(
                [*self._python_beside_it(), "-", *arguments],
                stdin=code,
                stdout=subprocess.PIPE,
            )
        assert process.stdout
        if not process.stdout.readline():
            raise RealLedFxError(f"{script.name} did not start")

    def remove(self) -> None:
        """Take away all that the tests made."""
        self.stop()
        shutil.rmtree(self.config, ignore_errors=True)

    async def ask(self, method: str, path: str, body: Json = None) -> Json:
        """Use its API, as its own page does."""
        assert self.session
        url = f"http://{self.host}:{self.port}/api/v2/{path}"
        async with self.session.request(method, url, json=body) as response:
            text = await response.text()
        if not response.ok:
            raise RealLedFxError(f"{method} {path}: {response.status} {text[:500]}")
        return json.loads(text) if text else None

    async def add_light(self, name: str, pixels: int = 30, **config: Json) -> str:
        """Add a light without LEDs, and return its id."""
        new = {"type": "dummy", "config": {"name": name, "pixel_count": pixels}}
        await self.ask("POST", "devices", new)
        [light] = [v for v in await self.ask("GET", "virtuals") if v["name"] == name]
        if config:
            await self.ask("PATCH", f"virtuals/{light['id']}", {"config": config})
        light_id: str = light["id"]
        return light_id

    async def light(self, light_id: str) -> Json:
        """Return a light."""
        return await self.ask("GET", f"virtuals/{light_id}")

    async def run(self, light_id: str, effect_type: str, **config: Json) -> None:
        """Start an effect."""
        effect = {"type": effect_type, "config": config}
        await self.ask("PUT", f"virtuals/{light_id}/effect", effect)

    async def color_shown(self, light_id: str) -> tuple[int, int, int]:
        """Return the color of a light's last LED, as LedFx draws it now."""
        assert self.session
        url = f"http://{self.host}:{self.port}/api/v2/websocket"
        async with self.session.ws_connect(url) as socket:
            look = {"type": "subscribe_virtual_preview", "id": 1}
            await socket.send_json(look | {"virtual_id": light_id})
            async for message in socket:
                if message.type is WSMsgType.BINARY:
                    red, green, blue = message.data[-3:]
                    return red, green, blue
        raise RealLedFxError("LedFx ended the connection")

    async def add_playlist(
        self, name: str, light_id: str, effects: Sequence[str], seconds: float
    ) -> str:
        """Add a playlist with a scene for each effect, and return its id."""
        items = []
        for effect in effects:
            await self.run(light_id, effect)
            scene = await self.ask("POST", "scenes", {"name": f"{name} {effect}"})
            items.append({"scene_id": scene["id"], "duration_ms": int(seconds * 1000)})
        new = {"name": name, "items": items}
        playlist_id: str = (await self.ask("POST", "playlists", new))["id"]
        return playlist_id

    async def make_empty(self) -> None:
        """Delete what an earlier test left."""
        as_after_a_start = {"lights_off": False, "sending_paused": False}
        await self.ask("PATCH", "system", as_after_a_start)
        settings = {"global_brightness": 1, "silence_scene": {"enabled": False}}
        await self.ask("PATCH", "config", settings)
        for kind in ("integrations", "playlists", "scenes", "devices", "virtuals"):
            for each in await self.ask("GET", kind):
                # A virtual goes with its device.
                with contextlib.suppress(RealLedFxError):
                    await self.ask("DELETE", f"{kind}/{each['id']}")
        assert await self.ask("GET", "virtuals") == []


class LedFxOfACheckout(RealLedFx):
    """LedFx as its code is in a folder now."""

    host = "127.0.0.1"

    def __init__(self, folder: Path, code: Path) -> None:
        """Check that it can be started, and reaches nobody."""
        super().__init__(folder)
        self._code = code.resolve()
        self._python = self._code / ".venv" / "bin" / "python"
        self._log = folder / "said.log"
        self._process: subprocess.Popen[bytes] | None = None
        if not self._python.exists():
            raise RealLedFxError(f"First run this there: uv sync ({self._code})")
        others = {name for _, name in socket.if_nameindex()} - {"lo"}
        if others:
            raise RealLedFxError(
                f"This LedFx could reach your lights, by {', '.join(sorted(others))}."
                " Use scripts/try-ledfx, which closes the network first"
            )
        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]

    @override
    def _start(self) -> None:
        environment = {
            name: value
            for name, value in os.environ.items()
            if name not in ("VIRTUAL_ENV", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS")
        }
        environment |= {
            "PYTHONPATH": str(self._code),
            # No sound input: it would be the microphone of whoever runs this.
            "PULSE_SERVER": "unix:/nonexistent",
            "ALSA_CONFIG_PATH": os.devnull,
        }
        with self._log.open("wb") as log:
            self._process = subprocess.Popen(
                [
                    *(self._python, "-m", "ledfx", "--offline", "--no-tray", "-v"),
                    *("--host", self.host, "--port", str(self.port)),
                    *("--config", str(self.config)),
                ],
                cwd=self.config,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
            )

    @override
    def stop(self) -> None:
        """Stop it, as somebody would."""
        if self._process is None:
            return
        self._process.terminate()
        try:
            self._process.wait(_STOP_SECONDS)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        self._process = None

    @override
    def _python_beside_it(self) -> list[str]:
        """Return the command for LedFx's Python, on the same computer as LedFx."""
        return [str(self._python)]

    @override
    def is_running(self) -> bool:
        """Return whether its process is there."""
        return self._process is not None and self._process.poll() is None

    @override
    def log(self) -> str:
        """Return what it said since its last start."""
        return self._log.read_text(errors="replace")


class LedFxOfAnImage(RealLedFx):
    """LedFx in a container, on a network without a way out."""

    port = 8888

    def __init__(self, folder: Path, image: str) -> None:
        """Make its container."""
        super().__init__(folder)
        self.name = f"ledfx-for-tests-{uuid4().hex[:8]}"  # its network's too
        # It has a user of its own, who writes there.
        folder.chmod(0o777)
        self._volume = f"{folder}:/home/ledfx/ledfx-config"
        self._image = image
        run("docker", "network", "create", "--internal", self.name)
        try:
            run(
                *("docker", "create", "--name", self.name, "--network", self.name),
                *("--volume", self._volume, image, "--offline", "-v"),
            )
        except RealLedFxError:
            run("docker", "network", "rm", self.name)
            raise

    def _in_its_folder(self, script: str, given: str | None = None) -> str:
        """Run a script as its user, who alone may read its files."""
        return run(
            *("docker", "run", "--rm", "--interactive", "--network", "none"),
            *("--volume", self._volume, "--workdir", "/home/ledfx/ledfx-config"),
            *("--entrypoint", "sh", self._image, "-c", script),
            given=given,
        )

    @override
    def exchange_settings(self, new: str) -> str:
        """Write its config.json while it is stopped, and return the one before."""
        old = self._in_its_folder("cat config.json")
        self._in_its_folder("cat > config.json", new)
        return old

    @override
    def _start(self) -> None:
        run("docker", "start", self.name)
        address = "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"
        self.host = run("docker", "inspect", "--format", address, self.name)

    @override
    def stop(self) -> None:
        """Stop it, as somebody would."""
        run("docker", "stop", "--time", str(_STOP_SECONDS), self.name)

    @override
    def _python_beside_it(self) -> list[str]:
        """Return the command for LedFx's Python, on the same computer as LedFx."""
        return ["docker", "exec", "--interactive", self.name, "python"]

    @override
    def is_running(self) -> bool:
        """Return whether its process is there."""
        state = "{{.State.Running}}"
        return run("docker", "inspect", "--format", state, self.name) == "true"

    @override
    def log(self) -> str:
        """Return what it said, also before its last start."""
        both = subprocess.run(
            ["docker", "logs", self.name],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
        return both.stdout

    @override
    def remove(self) -> None:
        """Take away all that the tests made."""
        run("docker", "rm", "--force", "--volumes", self.name)
        run("docker", "network", "rm", self.name)
        self._in_its_folder("find . -mindepth 1 -delete")
        shutil.rmtree(self.config, ignore_errors=True)


def make_ledfx(folder: Path, which: str) -> RealLedFx:
    """Return the LedFx that --ledfx names: a folder with its code, or an image."""
    if (Path(which) / "ledfx" / "__main__.py").exists():
        return LedFxOfACheckout(folder, Path(which))
    if which.startswith((".", "/", "~")):
        raise RealLedFxError(f"There is no LedFx in {which}")
    return LedFxOfAnImage(folder, which)
