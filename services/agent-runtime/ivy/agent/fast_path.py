"""Lightweight deterministic fast-path router for simple, safe tasks."""

from __future__ import annotations

import re

from ivy_contracts import LocaleCode
from pydantic import BaseModel, ConfigDict, Field


class FastPathMatch(BaseModel):
    """Typed result when an instruction qualifies for deterministic fast-path execution."""

    model_config = ConfigDict(extra="forbid")

    intent_kind: str
    goal: str
    step_title: str
    tool_name: str
    arguments: dict[str, object] = Field(default_factory=dict)
    locale: LocaleCode = LocaleCode.EN_IN
    risk_tier: str = "low"


_MULTI_STEP_MARKERS = re.compile(
    r"\b(?:and\s+then|then|after\s+that|followed\s+by|before|while|send|email|delete|submit|fill)\b",
    re.IGNORECASE,
)


def try_match_fast_path(instruction: str, locale: LocaleCode) -> FastPathMatch | None:
    """Match simple deterministic single-step instructions without invoking LangGraph."""
    text = instruction.strip()
    if not text or len(text) > 220:
        return None
    if _MULTI_STEP_MARKERS.search(text) or " and " in text.lower():
        return None

    lowered = text.lower().rstrip(".!?")

    if lowered in (
        "open chrome",
        "launch chrome",
        "start chrome",
        "open google chrome",
    ):
        return FastPathMatch(
            intent_kind="open_application",
            goal="Open Chrome",
            step_title="Open Chrome application",
            tool_name="desktop.open_application",
            arguments={"app_id": "chrome"},
            locale=locale,
            risk_tier="low",
        )

    if lowered in (
        "open calculator",
        "launch calculator",
        "start calculator",
        "open calc",
    ):
        return FastPathMatch(
            intent_kind="open_application",
            goal="Open calculator",
            step_title="Open Calculator application",
            tool_name="desktop.open_application",
            arguments={"app_id": "calculator"},
            locale=locale,
            risk_tier="low",
        )

    if lowered in (
        "open notepad",
        "launch notepad",
        "open notes",
        "launch notes",
    ):
        app_id = "notes" if "notes" in lowered else "notepad"
        return FastPathMatch(
            intent_kind="open_application",
            goal=f"Open {app_id}",
            step_title=f"Open {app_id.capitalize()}",
            tool_name="desktop.open_application",
            arguments={"app_id": app_id},
            locale=locale,
            risk_tier="low",
        )

    if lowered in (
        "read the active window title",
        "read active window title",
        "get active window",
        "get active window title",
        "what is the active window",
        "inspect active window",
        "inspect the active window",
    ):
        return FastPathMatch(
            intent_kind="inspect_active_window",
            goal="Read active window title",
            step_title="Inspect active window title",
            tool_name="desktop.get_active_window",
            arguments={},
            locale=locale,
            risk_tier="low",
        )

    folder_match = re.match(
        r"^(?:create|make)\s+(?:a\s+)?(?:folder|directory)\s+(?:named|called)?\s*['\"]?([A-Za-z0-9_./-]+)['\"]?$",
        text.rstrip(".!?"),
        re.IGNORECASE,
    )
    if folder_match:
        folder_name = folder_match.group(1).strip()
        if folder_name and folder_name.lower() not in {"named", "called"}:
            return FastPathMatch(
                intent_kind="create_folder",
                goal=f"Create folder '{folder_name}'",
                step_title=f"Create workspace folder '{folder_name}'",
                tool_name="filesystem.create_directory",
                arguments={"relative_path": folder_name, "exist_ok": True},
                locale=locale,
                risk_tier="medium",
            )

    if lowered in ("list workspace files", "list files", "list workspace"):
        return FastPathMatch(
            intent_kind="list_workspace",
            goal="List workspace directory",
            step_title="List workspace files and folders",
            tool_name="filesystem.list_directory",
            arguments={"relative_path": "."},
            locale=locale,
            risk_tier="low",
        )

    return None
