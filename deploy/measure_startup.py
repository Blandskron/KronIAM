"""Mide el arranque en frío (M2) y el rearranque (M3) de una imagen local.

Uso: ``python deploy/measure_startup.py kroniam:0.1.0 [--runs 20]``

Cuenta desde que se lanza ``docker`` hasta que ``/health/ready`` responde 200,
consultándolo cada 100 ms. No incluye la descarga. Va en serie, para no competir consigo.
"""

import argparse
import http.client
import math
import socket
import subprocess
import sys
import time
import uuid

TIMEOUT = 120
PASSWORD = uuid.uuid4().hex


def docker(*arguments: str, stdin: str = "") -> None:
    subprocess.run(["docker", *arguments], input=stdin, check=True, capture_output=True, text=True)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def is_ready(port: int) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/health/ready")
        return connection.getresponse().status == 200
    except OSError, http.client.HTTPException:
        return False
    finally:
        connection.close()


def timed(port: int, *command: str) -> float:
    start = time.perf_counter()
    docker(*command)
    while not is_ready(port):
        if time.perf_counter() - start > TIMEOUT:
            raise TimeoutError(f"{command[0]}: no está listo en {TIMEOUT} s")
        time.sleep(0.1)
    return time.perf_counter() - start


def cold(image: str, name: str) -> float:
    """Contenedor y volumen nuevos."""
    port = free_port()
    try:
        return timed(
            port, "run", "--detach", "--name", name, f"--publish=127.0.0.1:{port}:8000", image
        )
    finally:
        docker("rm", "--force", "--volumes", name)


def restarts(image: str, name: str, runs: int) -> list[float]:
    """El mismo contenedor, ya inicializado, tras una parada ordenada."""
    port = free_port()
    try:
        timed(port, "run", "--detach", "--name", name, f"--publish=127.0.0.1:{port}:8000", image)
        docker("exec", "--interactive", name, "sh", "-c", "cat > /tmp/p", stdin=PASSWORD)
        owner = ("create-owner", "--email", "medida@example.org", "--password-file", "/tmp/p")  # noqa: S108
        docker("exec", name, "kroniam", *owner)
        times = []
        for _ in range(runs):
            docker("stop", name)
            times.append(timed(port, "start", name))
        return times
    finally:
        docker("rm", "--force", "--volumes", name)


def percentile(values: list[float], percent: int) -> float:
    """Rango más próximo: siempre es un valor medido."""
    return sorted(values)[math.ceil(len(values) * percent / 100) - 1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("image")
    parser.add_argument("--runs", type=int, default=20)
    options = parser.parse_args()
    name = f"kroniam-measure-{uuid.uuid4().hex[:8]}"
    results = {
        "M2 arranque en frío": [cold(options.image, name) for _ in range(options.runs)],
        "M3 rearranque": restarts(options.image, name, options.runs),
    }
    for label, times in results.items():
        p50, p95 = percentile(times, 50), percentile(times, 95)
        print(f"{label}: n={len(times)} p50={p50:.1f} s p95={p95:.1f} s máx={max(times):.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
