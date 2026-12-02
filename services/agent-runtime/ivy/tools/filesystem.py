"""Strictly path-jailed filesystem adapter for Ivy automation tools.

No arbitrary OS filesystem traversal, symlink escape, or destructive overwrite
operations are exposed through this adapter.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ivy_contracts import ErrorCode

from ivy.core.errors import IvyRuntimeException


class ScopedFilesystemAdapter:
    """Confines safe filesystem operations inside an explicit workspace root."""

    def __init__(self, workspace_root: Path) -> None:
        self._root = workspace_root.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def root(self) -> Path:
        return self._root

    def resolve_safe_path(self, relative_path: str) -> Path:
        """Resolve a user/agent supplied relative path within the jailed root."""
        cleaned = relative_path.strip()
        if "\x00" in cleaned:
            raise IvyRuntimeException(
                ErrorCode.POLICY_BLOCKED,
                "Path contains null bytes.",
                http_status=400,
            )

        if not cleaned:
            cleaned = "."

        candidate_raw = Path(cleaned)
        # Block absolute POSIX paths, Windows drive/UNC paths, and explicit '..' traversal.
        if (
            candidate_raw.is_absolute()
            or cleaned.startswith(("/", "\\"))
            or (len(cleaned) >= 2 and cleaned[1] == ":" and cleaned[0].isalpha())
            or ".." in candidate_raw.parts
        ):
            raise IvyRuntimeException(
                ErrorCode.POLICY_BLOCKED,
                f"Path '{relative_path}' escapes the permitted automation workspace.",
                http_status=403,
            )

        candidate = self._root.joinpath(*candidate_raw.parts)

        # Reject symlinks along the path to prevent symlink-based workspace escapes.
        cursor = self._root
        for part in candidate_raw.parts:
            if part in ("", "."):
                continue
            cursor = cursor / part
            if cursor.is_symlink():
                raise IvyRuntimeException(
                    ErrorCode.POLICY_BLOCKED,
                    f"Symbolic link '{part}' is not permitted inside automation workspace.",
                    http_status=403,
                )

        resolved = candidate.resolve(strict=False)
        if resolved != self._root and not resolved.is_relative_to(self._root):
            raise IvyRuntimeException(
                ErrorCode.POLICY_BLOCKED,
                f"Resolved path '{resolved}' escapes the permitted automation workspace.",
                http_status=403,
            )
        return resolved

    def list_directory(
        self,
        relative_path: str = ".",
        max_entries: int = 200,
    ) -> dict[str, Any]:
        target = self.resolve_safe_path(relative_path)
        if not target.exists() or not target.is_dir():
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                f"Directory '{relative_path}' does not exist in workspace.",
                http_status=404,
            )

        entries: list[dict[str, Any]] = []
        with os.scandir(target) as it:
            ordered = sorted(
                it, key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower())
            )
            for item in ordered[:max_entries]:
                is_link = item.is_symlink()
                is_dir = False if is_link else item.is_dir(follow_symlinks=False)
                is_file = False if is_link else item.is_file(follow_symlinks=False)
                size_bytes = 0
                if is_file:
                    size_bytes = item.stat(follow_symlinks=False).st_size
                rel = Path(item.path).relative_to(self._root).as_posix()
                entries.append(
                    {
                        "name": item.name,
                        "relative_path": rel,
                        "kind": "symlink" if is_link else ("dir" if is_dir else "file"),
                        "size_bytes": size_bytes,
                    }
                )

        return {
            "workspace_root": str(self._root),
            "relative_path": target.relative_to(self._root).as_posix() or ".",
            "entries": entries,
            "truncated": len(ordered) > max_entries if "ordered" in locals() else False,
        }

    def create_directory(
        self,
        relative_path: str,
        exist_ok: bool = True,
    ) -> dict[str, Any]:
        target = self.resolve_safe_path(relative_path)
        if target == self._root:
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                "Specify a subdirectory path inside the workspace root.",
                http_status=400,
            )
        if target.exists() and not target.is_dir():
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                f"Path '{relative_path}' already exists as a file.",
                http_status=409,
            )
        already_existed = target.exists()
        if already_existed and not exist_ok:
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                f"Directory '{relative_path}' already exists.",
                http_status=409,
            )

        target.mkdir(parents=True, exist_ok=True)
        # Post-action verification: confirm directory exists and appears in parent listing.
        verified = target.is_dir() and any(
            child.name == target.name and child.is_dir() for child in target.parent.iterdir()
        )
        return {
            "relative_path": target.relative_to(self._root).as_posix(),
            "created": not already_existed,
            "verified_exists": verified,
        }

    def read_file(
        self,
        relative_path: str,
        max_bytes: int = 32_768,
    ) -> dict[str, Any]:
        target = self.resolve_safe_path(relative_path)
        if not target.exists() or not target.is_file():
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                f"File '{relative_path}' does not exist in workspace.",
                http_status=404,
            )
        if max_bytes < 1 or max_bytes > 262_144:
            max_bytes = min(max(max_bytes, 1), 262_144)

        total_bytes = target.stat().st_size
        with target.open("rb") as fh:
            raw = fh.read(max_bytes)

        text = raw.decode("utf-8", errors="replace")
        return {
            "relative_path": target.relative_to(self._root).as_posix(),
            "size_bytes": total_bytes,
            "truncated": total_bytes > len(raw),
            "content": text,
        }

    def write_file(
        self,
        relative_path: str,
        content: str,
        overwrite: bool = True,
    ) -> dict[str, Any]:
        target = self.resolve_safe_path(relative_path)
        if target == self._root:
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                "Specify a file path inside the workspace root.",
                http_status=400,
            )
        if target.exists() and target.is_dir():
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                f"Path '{relative_path}' is a directory.",
                http_status=409,
            )
        if target.exists() and not overwrite:
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                f"File '{relative_path}' already exists and overwrite=False.",
                http_status=409,
            )

        target.parent.mkdir(parents=True, exist_ok=True)
        encoded = content.encode("utf-8")
        target.write_bytes(encoded)
        verified = target.is_file() and target.stat().st_size == len(encoded)
        return {
            "relative_path": target.relative_to(self._root).as_posix(),
            "bytes_written": len(encoded),
            "verified_written": verified,
        }

    def delete_file(self, relative_path: str) -> dict[str, Any]:
        target = self.resolve_safe_path(relative_path)
        if target == self._root:
            raise IvyRuntimeException(
                ErrorCode.POLICY_BLOCKED,
                "Cannot delete the workspace root directory.",
                http_status=403,
            )
        if not target.exists():
            raise IvyRuntimeException(
                ErrorCode.VALIDATION_ERROR,
                f"File '{relative_path}' does not exist in workspace.",
                http_status=404,
            )
        if target.is_dir():
            raise IvyRuntimeException(
                ErrorCode.POLICY_BLOCKED,
                "Recursive directory deletion is blocked by safety policy.",
                http_status=403,
            )
        target.unlink()
        verified_deleted = not target.exists()
        return {
            "relative_path": target.relative_to(self._root).as_posix(),
            "verified_deleted": verified_deleted,
        }

