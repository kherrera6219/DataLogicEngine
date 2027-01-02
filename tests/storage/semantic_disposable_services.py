"""Opt-in synthetic SQL/Chroma qualification. Never attach to configured services."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, suppress
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import secrets
import socketserver
import subprocess
import threading
import time

from sqlalchemy import URL, create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from backend.storage.chroma_http import ChromaHttpClient, ChromaHttpError

_LOCK = (
    Path(__file__).resolve().parents[2]
    / "deploy/internal-data-plane.candidate-lock.json"
)
_HOST = "127.0.0.1"
_CONTEXT = "desktop-linux"
_DOCKER = ("docker", "--context", _CONTEXT)


def _docker(*args: str, env: dict[str, str] | None = None) -> str:
    return subprocess.run(
        [*_DOCKER, *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
        env=os.environ | (env or {}),
    ).stdout.strip()


def _images() -> tuple[str, str]:
    endpoint = _docker(
        "context", "inspect", _CONTEXT, "--format", "{{.Endpoints.docker.Host}}"
    )
    if endpoint != "npipe:////./pipe/dockerDesktopLinuxEngine":
        raise RuntimeError("Disposable fixture requires local Docker Desktop Linux")
    services = json.loads(_LOCK.read_text(encoding="utf-8"))["services"]
    if services["chromadb"]["server_implementation"] != "rust_single_node_binary":
        raise RuntimeError("Expected Chroma Rust service")

    def pinned(name: str, repo: str, version: str) -> str:
        service = services[name]
        image = service["image"]
        if service["version"] != version or not re.fullmatch(
            re.escape(repo) + "@sha256:[0-9a-f]{64}", image
        ):
            raise RuntimeError(f"Unexpected {name} candidate")
        digest = _docker(
            "image",
            "inspect",
            "--platform",
            "linux/amd64",
            "--format",
            "{{.Descriptor.digest}}",
            image,
        )
        if digest != service["linux_amd64_digest"]:
            raise RuntimeError(f"Unexpected {name} platform digest")
        return image

    return (
        pinned("postgresql", "docker.io/library/postgres", "18.4"),
        pinned("chromadb", "docker.io/chromadb/chroma", "1.5.9"),
    )


def _created_id(*args: str, env: dict[str, str] | None = None) -> str:
    identifier = _docker(*args, env=env)
    if not re.fullmatch("[0-9a-f]{64}", identifier):
        raise RuntimeError("Docker did not return a full resource ID")
    return identifier


# Docker Desktop ignores published ports on internal bridges. Carry bytes
# through the local Docker pipe and the PostgreSQL image's own bash instead.
# Both destinations are the private IPv4 addresses inspected after creation.
# Forward short reads immediately, including the initial SQL auth handshake.
_BRIDGE = """
exec 4<&0 3<>"/dev/tcp/$1/$2" || exit 1
dd bs=32768 status=none <&4 >&3 & writer=$!
dd bs=32768 status=none <&3 & reader=$!
wait -n
kill "$writer" "$reader" 2>/dev/null
wait
"""


@contextmanager
def _relay(postgres_id: str, target: IPv4Address, port: int) -> Iterator[int]:
    command = [
        *_DOCKER,
        "exec",
        "-i",
        "--user",
        "postgres",
        postgres_id,
        "bash",
        "-c",
        _BRIDGE,
        "bridge",
        str(target),
        str(port),
    ]
    stopping = threading.Event()

    class Bridge(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            # A blocked Winsock recv can outlive shutdown on another thread.
            self.request.settimeout(0.5)
            with subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ) as process:
                assert process.stdin and process.stdout
                source, sink = process.stdout, process.stdin

                def receive() -> None:
                    with suppress(OSError):
                        while block := source.read1(65536):
                            self.request.sendall(block)

                reader = threading.Thread(target=receive)
                reader.start()
                try:
                    with suppress(OSError):
                        while reader.is_alive() and not stopping.is_set():
                            try:
                                block = self.request.recv(65536)
                            except TimeoutError:
                                continue
                            if not block:
                                break
                            sink.write(block)
                            sink.flush()
                finally:
                    with suppress(OSError):
                        sink.close()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    reader.join()

    with socketserver.ThreadingTCPServer((_HOST, 0), Bridge) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.1,))
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            stopping.set()
            server.shutdown()
            thread.join()


def _wait_ready(url: URL, port: int) -> None:
    engine = create_engine(url, poolclass=NullPool)
    deadline = time.monotonic() + 30
    try:
        with ChromaHttpClient(host=_HOST, port=port, timeout_seconds=2) as client:
            while True:
                try:
                    with engine.connect() as sql:
                        row = sql.exec_driver_sql(
                            "SELECT current_setting('server_version_num'), current_database(), current_user"
                        ).one()
                    if tuple(row) != ("180004", url.database, url.username):
                        raise RuntimeError("Unexpected PostgreSQL version or identity")
                    # The pinned 1.5.9 Rust image reports 1.0.0 on /api/v2/version.
                    # Verify the actual image by digest before starting it.
                    if client.get_version() != "1.0.0":
                        raise RuntimeError("Unexpected Rust Chroma version")
                    return
                except (OperationalError, ChromaHttpError) as exc:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            "Disposable services did not become ready"
                        ) from exc
                    time.sleep(0.25)
    finally:
        engine.dispose()


@contextmanager
def disposable_services() -> Iterator[tuple[URL, int]]:
    """Yield a fresh PostgreSQL URL and Rust Chroma port on IPv4 loopback."""
    postgres, chroma = _images()
    prefix = f"dle-synthetic-{secrets.token_hex(12)}"
    with ExitStack() as cleanup:
        network = _created_id("network", "create", "--internal", prefix)
        cleanup.callback(_docker, "network", "rm", network)

        def start(
            image: str, port: int, data: str, env: dict[str, str]
        ) -> tuple[str, IPv4Address]:
            container = _created_id(
                "container",
                "create",
                "--pull=never",
                "--platform=linux/amd64",
                "--name",
                f"{prefix}-{port}",
                "--network",
                network,
                "--tmpfs",
                f"{data}:rw,nosuid,nodev,noexec,size=512m",
                *(f"--env={key}" for key in env),
                image,
                env=env,
            )
            cleanup.callback(
                _docker, "container", "rm", "--force", "--volumes", container
            )
            _docker("container", "start", container)
            networks = json.loads(
                _docker(
                    "container",
                    "inspect",
                    "--format",
                    "{{json .NetworkSettings.Networks}}",
                    container,
                )
            )
            (binding,) = networks.values()
            if binding["NetworkID"] != network:
                raise RuntimeError("Unexpected disposable service network")
            return container, IPv4Address(binding["IPAddress"])

        credentials = {
            "POSTGRES_USER": "fixture_" + secrets.token_hex(12),
            "POSTGRES_PASSWORD": secrets.token_urlsafe(32),
            "POSTGRES_DB": "synthetic_" + secrets.token_hex(12),
        }
        pg_id, pg_address = start(postgres, 5432, "/var/lib/postgresql", credentials)
        _, chroma_address = start(
            chroma,
            8000,
            "/data",
            {
                "ANONYMIZED_TELEMETRY": "FALSE",
                "CHROMA_ANONYMIZED_TELEMETRY": "FALSE",
                "PERSIST_DIRECTORY": "/data",
                "ALLOW_RESET": "FALSE",
            },
        )
        pg_port = cleanup.enter_context(_relay(pg_id, pg_address, 5432))
        chroma_port = cleanup.enter_context(_relay(pg_id, chroma_address, 8000))
        url = URL.create(
            "postgresql+psycopg2",
            username=credentials["POSTGRES_USER"],
            password=credentials["POSTGRES_PASSWORD"],
            database=credentials["POSTGRES_DB"],
            host=_HOST,
            port=pg_port,
            query={"hostaddr": _HOST, "connect_timeout": "2", "sslmode": "disable"},
        )
        _wait_ready(url, chroma_port)
        yield url, chroma_port
