"""Sidecar CLI entrypoint: binds loopback socket, runs uvicorn, and emits JSON readiness line."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys

import uvicorn

from ivy.core.config import RuntimeSettings
from ivy.main import create_app


class HandshakeServer(uvicorn.Server):
    """Uvicorn server that emits a single readiness JSON object on stdout once bound."""

    def __init__(self, config: uvicorn.Config, bound_port: int, app_ref: object) -> None:
        super().__init__(config)
        self._bound_port = bound_port
        self._app_ref = app_ref

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        payload = {
            "event": "ready",
            "host": "127.0.0.1",
            "port": self._bound_port,
            "pid": os.getpid(),
        }
        sys.stdout.write(json.dumps(payload) + "\n")
        sys.stdout.flush()


def main() -> int:
    settings = RuntimeSettings()
    if not settings.ipc_token.get_secret_value():
        sys.stderr.write("IVY_IPC_TOKEN must be set before launching agent-runtime.\n")
        return 2

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", settings.runtime_port))
    sock.listen(64)
    sock.setblocking(False)
    bound_port = int(sock.getsockname()[1])

    application = create_app(settings)
    application.state.bound_port = bound_port

    config = uvicorn.Config(
        application,
        host="127.0.0.1",
        port=bound_port,
        log_config=None,
        access_log=False,
        ws="websockets",
    )
    server = HandshakeServer(config, bound_port, application)
    try:
        asyncio.run(server.serve(sockets=[sock]))
    finally:
        sock.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
