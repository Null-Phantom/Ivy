"""Cross-language parity tests validating shared fixtures against JSON Schema & Pydantic v2."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from ivy_contracts import (
    AppEventEnvelope,
    ApprovalDecision,
    ApprovalRequest,
    AudioDeviceInfo,
    CreateTaskRequest,
    IvyError,
    MemoryEntry,
    MemorySettings,
    PermissionSnapshot,
    RuntimeCapabilities,
    RuntimeHealth,
    ScreenCaptureFrame,
    Task,
    ToolCall,
    ToolResult,
    ToolSpecSummary,
    UiElementNode,
    VoiceLipSyncFrame,
    VoiceMetrics,
    VoiceSession,
    VoiceTranscript,
    WindowInfo,
)
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError
from referencing import Registry, Resource

REPO_ROOT = Path(__file__).resolve().parents[3]
CONTRACTS_DIR = REPO_ROOT / "packages" / "contracts"
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "contracts"

MODELS: dict[str, tuple[type[BaseModel], str]] = {
    "Task": (Task, "https://ivy.local/contracts/v1/schemas/task.schema.json#/$defs/Task"),
    "CreateTaskRequest": (
        CreateTaskRequest,
        "https://ivy.local/contracts/v1/schemas/task.schema.json#/$defs/CreateTaskRequest",
    ),
    "ToolCall": (
        ToolCall,
        "https://ivy.local/contracts/v1/schemas/tool-call.schema.json#/$defs/ToolCall",
    ),
    "ToolResult": (
        ToolResult,
        "https://ivy.local/contracts/v1/schemas/tool-result.schema.json#/$defs/ToolResult",
    ),
    "PermissionSnapshot": (
        PermissionSnapshot,
        "https://ivy.local/contracts/v1/schemas/permission.schema.json#/$defs/PermissionSnapshot",
    ),
    "ApprovalRequest": (
        ApprovalRequest,
        "https://ivy.local/contracts/v1/schemas/approval.schema.json#/$defs/ApprovalRequest",
    ),
    "ApprovalDecision": (
        ApprovalDecision,
        "https://ivy.local/contracts/v1/schemas/approval.schema.json#/$defs/ApprovalDecision",
    ),
    "AudioDeviceInfo": (
        AudioDeviceInfo,
        "https://ivy.local/contracts/v1/schemas/voice-session.schema.json#/$defs/AudioDeviceInfo",
    ),
    "VoiceLipSyncFrame": (
        VoiceLipSyncFrame,
        "https://ivy.local/contracts/v1/schemas/voice-session.schema.json#/$defs/VoiceLipSyncFrame",
    ),
    "VoiceMetrics": (
        VoiceMetrics,
        "https://ivy.local/contracts/v1/schemas/voice-session.schema.json#/$defs/VoiceMetrics",
    ),
    "VoiceSession": (
        VoiceSession,
        "https://ivy.local/contracts/v1/schemas/voice-session.schema.json#/$defs/VoiceSession",
    ),
    "VoiceTranscript": (
        VoiceTranscript,
        "https://ivy.local/contracts/v1/schemas/voice-session.schema.json#/$defs/VoiceTranscript",
    ),
    "IvyError": (
        IvyError,
        "https://ivy.local/contracts/v1/schemas/error.schema.json#/$defs/IvyError",
    ),
    "AppEventEnvelope": (
        AppEventEnvelope,
        "https://ivy.local/contracts/v1/events/app-event.schema.json#/$defs/AppEventEnvelope",
    ),
    "RuntimeHealth": (
        RuntimeHealth,
        "https://ivy.local/contracts/v1/schemas/runtime.schema.json#/$defs/RuntimeHealth",
    ),
    "RuntimeCapabilities": (
        RuntimeCapabilities,
        "https://ivy.local/contracts/v1/schemas/runtime.schema.json#/$defs/RuntimeCapabilities",
    ),
    "WindowInfo": (
        WindowInfo,
        "https://ivy.local/contracts/v1/schemas/automation.schema.json#/$defs/WindowInfo",
    ),
    "UiElementNode": (
        UiElementNode,
        "https://ivy.local/contracts/v1/schemas/automation.schema.json#/$defs/UiElementNode",
    ),
    "ScreenCaptureFrame": (
        ScreenCaptureFrame,
        "https://ivy.local/contracts/v1/schemas/automation.schema.json#/$defs/ScreenCaptureFrame",
    ),
    "ToolSpecSummary": (
        ToolSpecSummary,
        "https://ivy.local/contracts/v1/schemas/automation.schema.json#/$defs/ToolSpecSummary",
    ),
    "MemoryEntry": (
        MemoryEntry,
        "https://ivy.local/contracts/v1/schemas/memory.schema.json#/$defs/MemoryEntry",
    ),
    "MemorySettings": (
        MemorySettings,
        "https://ivy.local/contracts/v1/schemas/memory.schema.json#/$defs/MemorySettings",
    ),
}


def _build_schema_registry() -> Registry[Any]:
    resources: list[tuple[str, Resource[Any]]] = []
    for folder in ("schemas", "events"):
        for schema_path in sorted((CONTRACTS_DIR / folder).glob("*.schema.json")):
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            schema_id = schema["$id"]
            resources.append((schema_id, Resource.from_contents(schema)))
    return Registry().with_resources(resources)


def _validator_for(registry: Registry[Any], ref_uri: str) -> Draft202012Validator:
    return Draft202012Validator(
        {"$ref": ref_uri},
        registry=registry,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


def test_valid_contract_fixtures_pass_jsonschema_and_pydantic() -> None:
    valid_samples: dict[str, list[dict[str, Any]]] = json.loads(
        (FIXTURES_DIR / "valid_samples.json").read_text(encoding="utf-8")
    )
    registry = _build_schema_registry()

    for name, samples in valid_samples.items():
        model_cls, schema_uri = MODELS[name]
        validator = _validator_for(registry, schema_uri)
        for sample in samples:
            validator.validate(sample)
            parsed = model_cls.model_validate(sample)
            assert parsed is not None


def test_invalid_contract_fixtures_fail_jsonschema_and_pydantic() -> None:
    invalid_samples: dict[str, list[dict[str, Any]]] = json.loads(
        (FIXTURES_DIR / "invalid_samples.json").read_text(encoding="utf-8")
    )
    registry = _build_schema_registry()

    for name, cases in invalid_samples.items():
        model_cls, schema_uri = MODELS[name]
        validator = _validator_for(registry, schema_uri)
        for case in cases:
            payload = case["payload"]
            errors = list(validator.iter_errors(payload))
            assert errors, f"JSON Schema unexpectedly accepted {name}:{case['case']}"
            with pytest.raises(ValidationError):
                model_cls.model_validate(payload)
