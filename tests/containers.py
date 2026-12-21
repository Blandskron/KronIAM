"""Contenedores reales para las pruebas de la imagen."""

import os
import subprocess
import time
import uuid

IMAGE = os.environ.get("KRONIAM_TEST_IMAGE", "")
POSTGRES = (
    "postgres:18-alpine@sha256:8b91ad9fee480dd9c050dd82285299bd6922db2a7cf19afb00fdb936ec561ce5"
)


def docker(*arguments: str, check: bool = True, stdin: str = "") -> str:
    result = subprocess.run(
        ["docker", *arguments], input=stdin, capture_output=True, encoding="utf-8", timeout=120
    )
    if check:
        assert result.returncode == 0, result.stderr
    return result.stdout + result.stderr


class Lab:
    """Contenedores, redes y volúmenes de una prueba, con un prefijo propio."""

    def __init__(self) -> None:
        self.prefix = f"kroniam-test-{uuid.uuid4().hex[:8]}"
        self.containers: list[str] = []
        self.volumes: list[str] = []
        self.networks: list[str] = []

    def volume(self) -> str:
        name = f"{self.prefix}-v{len(self.volumes)}"
        docker("volume", "create", name)
        self.volumes.append(name)
        return name

    def network(self) -> str:
        name = f"{self.prefix}-n{len(self.networks)}"
        docker("network", "create", name)
        self.networks.append(name)
        return name

    def run(self, *options: str, image: str = IMAGE, command: tuple[str, ...] = ()) -> str:
        name = f"{self.prefix}-c{len(self.containers)}"
        self.containers.append(name)
        docker("run", "--detach", "--name", name, *options, image, *command)
        return name

    def close(self) -> None:
        for name in self.containers:
            docker("rm", "--force", "--volumes", name, check=False)
        for name in self.volumes:
            docker("volume", "rm", name, check=False)
        for name in self.networks:
            docker("network", "rm", name, check=False)


def state(container: str, field: str) -> str:
    return docker("inspect", "--format", f"{{{{.State.{field}}}}}", container).strip()


def wait_healthy(container: str) -> None:
    for _ in range(180):
        if state(container, "Health.Status") == "healthy":
            return
        assert state(container, "Running") == "true", docker("logs", container)
        time.sleep(0.5)
    raise AssertionError(docker("logs", container))
