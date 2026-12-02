"""Authenticated client bridge and adapter protocol for OS-native desktop automation."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

import httpx
from ivy_contracts import ErrorCode

from ivy.core.errors import IvyRuntimeException

_ERROR_MAP: dict[str, ErrorCode] = {
    "unauthorized": ErrorCode.UNAUTHORIZED_IPC,
    "permission_denied": ErrorCode.PERMISSION_DENIED,
    "emergency_stop": ErrorCode.EMERGENCY_STOP,
    "element_not_found": ErrorCode.ELEMENT_NOT_FOUND,
    "unsupported_application": ErrorCode.UNSUPPORTED_APPLICATION,
    "capability_unavailable": ErrorCode.PROVIDER_UNAVAILABLE,
    "validation_error": ErrorCode.VALIDATION_ERROR,
    "tool_execution_failed": ErrorCode.TOOL_EXECUTION_FAILED,
}


@runtime_checkable
class DesktopHostAdapter(Protocol):
    """Abstract interface over native macOS/Windows desktop automation."""

    async def get_active_window(self) -> dict[str, Any]: ...

    async def list_windows(self) -> list[dict[str, Any]]: ...

    async def focus_window(self, app_name_or_id: str) -> dict[str, Any]: ...

    async def open_application(self, app_id: str) -> dict[str, Any]: ...

    async def close_application(self, app_id: str) -> dict[str, Any]: ...

    async def capture_screen(self) -> dict[str, Any]: ...

    async def find_elements(self, query: dict[str, Any]) -> list[dict[str, Any]]: ...

    async def click_element(self, query: dict[str, Any]) -> dict[str, Any]: ...

    async def type_text(self, text: str) -> dict[str, Any]: ...

    async def press_key(self, key: str, modifiers: list[str]) -> dict[str, Any]: ...

    async def mouse_action(self, payload: dict[str, Any]) -> dict[str, Any]: ...


class HostBridgeClient:
    """HTTP client communicating only with Rust's authenticated loopback automation bridge."""

    def __init__(self, base_url: str | None, token: str | None) -> None:
        self._base_url = base_url.rstrip("/") if base_url else None
        self._token = token or ""

    @property
    def is_configured(self) -> bool:
        return bool(self._base_url and self._token)

    async def get_active_window(self) -> dict[str, Any]:
        data = await self._request("GET", "/host/v1/windows/active")
        return dict(data)

    async def list_windows(self) -> list[dict[str, Any]]:
        data = await self._request("GET", "/host/v1/windows")
        return list(data) if isinstance(data, list) else []

    async def focus_window(self, app_name_or_id: str) -> dict[str, Any]:
        data = await self._request(
            "POST",
            "/host/v1/windows/focus",
            json_body={"app_name_or_id": app_name_or_id},
        )
        return dict(data)

    async def open_application(self, app_id: str) -> dict[str, Any]:
        data = await self._request(
            "POST",
            "/host/v1/apps/open",
            json_body={"app_id": app_id},
        )
        return dict(data)

    async def close_application(self, app_id: str) -> dict[str, Any]:
        data = await self._request(
            "POST",
            "/host/v1/apps/close",
            json_body={"app_id": app_id},
        )
        return dict(data)

    async def capture_screen(self) -> dict[str, Any]:
        data = await self._request("POST", "/host/v1/screen/capture")
        return dict(data)

    async def find_elements(self, query: dict[str, Any]) -> list[dict[str, Any]]:
        data = await self._request("POST", "/host/v1/elements/find", json_body=query)
        return list(data) if isinstance(data, list) else []

    async def click_element(self, query: dict[str, Any]) -> dict[str, Any]:
        data = await self._request("POST", "/host/v1/elements/click", json_body=query)
        return dict(data)

    async def type_text(self, text: str) -> dict[str, Any]:
        data = await self._request("POST", "/host/v1/input/type", json_body={"text": text})
        return dict(data)

    async def press_key(self, key: str, modifiers: list[str]) -> dict[str, Any]:
        data = await self._request(
            "POST",
            "/host/v1/input/hotkey",
            json_body={"key": key, "modifiers": modifiers},
        )
        return dict(data)

    async def mouse_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = await self._request("POST", "/host/v1/input/mouse", json_body=payload)
        return dict(data)

    async def _request(
        self,
        method: str,
        path: str,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        if not self._base_url or not self._token:
            raise IvyRuntimeException(
                ErrorCode.PROVIDER_UNAVAILABLE,
                "Desktop host automation bridge is not connected. "
                "Launch Ivy desktop host to enable OS automation.",
                http_status=503,
            )

        headers = {"Authorization": f"Bearer {self._token}"}
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                response = await client.request(
                    method,
                    f"{self._base_url}{path}",
                    headers=headers,
                    json=json_body,
                )
        except httpx.RequestError as exc:
            raise IvyRuntimeException(
                ErrorCode.TOOL_EXECUTION_FAILED,
                f"Host bridge communication failed: {exc}",
                http_status=502,
            ) from exc

        if response.status_code >= 400:
            raw_code = "tool_execution_failed"
            message = f"Host bridge error ({response.status_code})"
            try:
                body = response.json()
                err = body.get("error", {}) if isinstance(body, dict) else {}
                raw_code = str(err.get("code", raw_code))
                message = str(err.get("message", message))
            except ValueError:
                pass
            raise IvyRuntimeException(
                _ERROR_MAP.get(raw_code, ErrorCode.TOOL_EXECUTION_FAILED),
                message,
                http_status=response.status_code,
            )

        return response.json()
