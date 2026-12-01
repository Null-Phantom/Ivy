"""Localhost IPC bearer-token authentication for HTTP and WebSocket connections."""

from __future__ import annotations

import hmac

from fastapi import Depends, Header, Request, WebSocket
from ivy_contracts import ErrorCode, ErrorSeverity

from ivy.core.errors import IvyRuntimeException


def verify_bearer_token(expected_token: str, authorization_header: str | None) -> bool:
    """Validate `Authorization: Bearer <token>` in constant time."""
    if not expected_token or not authorization_header:
        return False
    prefix = "Bearer "
    if not authorization_header.startswith(prefix):
        return False
    supplied = authorization_header[len(prefix) :].strip()
    if not supplied:
        return False
    return hmac.compare_digest(expected_token.encode("utf-8"), supplied.encode("utf-8"))


async def require_ipc_auth(
    request: Request,
    authorization: str | None = Header(default=None),
) -> None:
    """FastAPI dependency enforcing authenticated localhost IPC on HTTP routes."""
    expected: str = request.app.state.ipc_token
    if not expected:
        raise IvyRuntimeException(
            ErrorCode.UNAUTHORIZED_IPC,
            "IPC token is not configured on this runtime instance.",
            severity=ErrorSeverity.CRITICAL,
            http_status=503,
        )
    if not verify_bearer_token(expected, authorization):
        raise IvyRuntimeException(
            ErrorCode.UNAUTHORIZED_IPC,
            "Missing or invalid localhost IPC bearer token.",
            severity=ErrorSeverity.WARNING,
            http_status=401,
        )


async def authenticate_websocket(websocket: WebSocket) -> bool:
    """Verify bearer token header during WebSocket handshake before accepting."""
    expected: str = websocket.app.state.ipc_token
    auth_header = websocket.headers.get("authorization")
    if not expected or not verify_bearer_token(expected, auth_header):
        await websocket.close(code=1008, reason="Unauthorized IPC WebSocket connection")
        return False
    return True


AuthDep = Depends(require_ipc_auth)
