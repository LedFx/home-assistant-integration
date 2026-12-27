"""Starts a LedFx for the tests: from an image, or from a checkout.

It never reaches anything real. A container is on a Docker network without a way out.
A checkout only starts where the network has nothing but this computer itself, which
scripts/try-ledfx sees to. It hears no microphone either.
"""

import contextlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from typing import Any
from uuid import uuid4

from aiohttp import ClientSession

Json = Any

_START_SECONDS = 90
_STOP_SECONDS = 15


class RealLedFxError(Exception):
    """LedFx can't be started, or refused what a test needs."""


def _run(*command: str) -> str:
    done = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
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
            if not subprocess.run(look, capture_output=True, check=False).returncode:  # noqa: S603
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

    async def make_empty(self) -> None:
        """Delete what an earlier test left."""
        await self.ask("PATCH", "system", {"lights_off": False})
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
            self._process = subprocess.Popen(  # noqa: S603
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

    def is_running(self) -> bool:
        """Return whether its process is there."""
        return self._process is not None and self._process.poll() is None

    def log(self) -> str:
        """Return what it said since its last start."""
        return self._log.read_text(errors="replace")


class LedFxOfAnImage(RealLedFx):
    """LedFx in a container, on a network without a way out."""

    port = 8888

    def __init__(self, folder: Path, image: str) -> None:
        """Make its container."""
        super().__init__(folder)
        self._name = f"ledfx-for-tests-{uuid4().hex[:8]}"
        # It has a user of its own, who writes there.
        folder.chmod(0o777)
        self._volume = f"{folder}:/home/ledfx/ledfx-config"
        self._image = image
        _run("docker", "network", "create", "--internal", self._name)
        try:
            _run(
                *("docker", "create", "--name", self._name, "--network", self._name),
                *("--volume", self._volume, image, "--offline", "-v"),
            )
        except RealLedFxError:
            _run("docker", "network", "rm", self._name)
            raise

    def _start(self) -> None:
        _run("docker", "start", self._name)
        address = "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"
        self.host = _run("docker", "inspect", "--format", address, self._name)

    def stop(self) -> None:
        """Stop it, as somebody would."""
        _run("docker", "stop", "--time", str(_STOP_SECONDS), self._name)

    def is_running(self) -> bool:
        """Return whether its process is there."""
        state = "{{.State.Running}}"
        return _run("docker", "inspect", "--format", state, self._name) == "true"

    def log(self) -> str:
        """Return what it said, also before its last start."""
        both = subprocess.run(  # noqa: S603
            ["docker", "logs", self._name],  # noqa: S607
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
        return both.stdout

    def remove(self) -> None:
        """Take away all that the tests made."""
        _run("docker", "rm", "--force", "--volumes", self._name)
        _run("docker", "network", "rm", self._name)
        # Its files belong to its user, not to ours.
        inside = ("--network", "none", "--entrypoint", "sh", self._image)
        empty = "find /home/ledfx/ledfx-config -mindepth 1 -delete"
        _run("docker", "run", "--rm", "--volume", self._volume, *inside, "-c", empty)
        shutil.rmtree(self.config, ignore_errors=True)


def make_ledfx(folder: Path, which: str) -> RealLedFx:
    """Return the LedFx that --ledfx names: a folder with its code, or an image."""
    if (Path(which) / "ledfx" / "__main__.py").exists():
        return LedFxOfACheckout(folder, Path(which))
    if which.startswith((".", "/", "~")):
        raise RealLedFxError(f"There is no LedFx in {which}")
    return LedFxOfAnImage(folder, which)
