#!/usr/bin/env python3
"""Deterministic contract code generator for Ivy.

Reads canonical JSON Schema (Draft 2020-12) files from `schemas/` and `events/`,
validates their structure, and generates synchronized Pydantic v2 models and
Zod v4 schemas + TypeScript types.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

CONTRACTS_ROOT = Path(__file__).resolve().parent.parent
SCHEMAS_DIR = CONTRACTS_ROOT / "schemas"
EVENTS_DIR = CONTRACTS_ROOT / "events"
PYTHON_OUT = CONTRACTS_ROOT / "generated" / "python" / "ivy_contracts" / "models.py"
TS_OUT = CONTRACTS_ROOT / "generated" / "ts" / "index.ts"

HEADER_COMMENT = (
    "AUTO-GENERATED FILE — DO NOT EDIT MANUALLY.\n"
    "Source of truth: packages/contracts/schemas/*.schema.json and events/*.schema.json\n"
    "Regenerate with: pnpm contracts:generate"
)


@dataclass(frozen=True)
class SchemaDef:
    name: str
    source_file: Path
    schema: dict[str, Any]


def load_definitions() -> dict[str, SchemaDef]:
    """Load and validate all JSON Schema files and collect unique $defs."""
    schema_files = sorted(SCHEMAS_DIR.glob("*.schema.json")) + sorted(
        EVENTS_DIR.glob("*.schema.json")
    )
    if not schema_files:
        raise RuntimeError(f"No schema files found under {CONTRACTS_ROOT}")

    defs: dict[str, SchemaDef] = {}
    for file_path in schema_files:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(raw)
        file_defs = raw.get("$defs", {})
        if not isinstance(file_defs, dict):
            raise ValueError(f"{file_path}: '$defs' must be an object")
        for def_name, def_schema in file_defs.items():
            if def_name in defs:
                raise ValueError(
                    f"Duplicate $defs symbol '{def_name}' in {file_path} "
                    f"(already defined in {defs[def_name].source_file})"
                )
            defs[def_name] = SchemaDef(
                name=def_name, source_file=file_path, schema=def_schema
            )
    return defs


def extract_refs(node: Any) -> set[str]:
    """Extract referenced definition names from a JSON Schema subtree."""
    refs: set[str] = set()
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            if "#/$defs/" not in ref:
                raise ValueError(f"Unsupported $ref format: {ref}")
            refs.add(ref.split("#/$defs/", 1)[1])
        for value in node.values():
            refs.update(extract_refs(value))
    elif isinstance(node, list):
        for item in node:
            refs.update(extract_refs(item))
    return refs


def topo_sort(defs: dict[str, SchemaDef]) -> list[SchemaDef]:
    """Topologically sort schema definitions so dependencies precede dependents."""
    ordered: list[SchemaDef] = []
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done

    def visit(name: str) -> None:
        current = state.get(name, 0)
        if current == 2:
            return
        if current == 1:
            raise ValueError(f"Cyclic $ref detected involving '{name}'")
        if name not in defs:
            raise KeyError(f"Referenced definition '{name}' does not exist")
        state[name] = 1
        for dep in sorted(extract_refs(defs[name].schema)):
            visit(dep)
        state[name] = 2
        ordered.append(defs[name])

    for def_name in sorted(defs):
        visit(def_name)
    return ordered


def resolve_ref_name(ref: str) -> str:
    if "#/$defs/" not in ref:
        raise ValueError(f"Unsupported $ref: {ref}")
    return ref.split("#/$defs/", 1)[1]


def py_escape_str(value: str) -> str:
    return json.dumps(value)


def unwrap_nullable_anyof(schema: dict[str, Any]) -> tuple[dict[str, Any], bool] | None:
    """Detect nullable pattern: anyOf: [<non-null>, {'type': 'null'}]."""
    any_of = schema.get("anyOf")
    if not isinstance(any_of, list) or len(any_of) != 2:
        return None
    non_null = [s for s in any_of if s != {"type": "null"}]
    if len(non_null) == 1 and {"type": "null"} in any_of:
        return non_null[0], True
    return None


def py_type_expr(
    schema: dict[str, Any], defs: dict[str, SchemaDef]
) -> tuple[str, list[str]]:
    """Convert a property JSON Schema to (python_type_annotation, field_kwargs)."""
    if "$ref" in schema:
        return resolve_ref_name(schema["$ref"]), []

    nullable_pair = unwrap_nullable_anyof(schema)
    if nullable_pair is not None:
        inner_schema, _ = nullable_pair
        inner_type, kwargs = py_type_expr(inner_schema, defs)
        return f"{inner_type} | None", kwargs

    if "const" in schema:
        return f"Literal[{py_escape_str(str(schema['const']))}]", []

    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        if len(schema_type) == 2 and "null" in schema_type:
            primary = next(t for t in schema_type if t != "null")
            sub = {**schema, "type": primary}
            inner_type, kwargs = py_type_expr(sub, defs)
            return f"{inner_type} | None", kwargs
        raise ValueError(f"Unsupported type union: {schema_type}")

    kwargs: list[str] = []
    if schema_type == "string":
        if schema.get("format") == "date-time":
            return "AwareDatetime", kwargs
        if "minLength" in schema:
            kwargs.append(f"min_length={int(schema['minLength'])}")
        if "maxLength" in schema:
            kwargs.append(f"max_length={int(schema['maxLength'])}")
        if "pattern" in schema:
            kwargs.append(f"pattern={py_escape_str(str(schema['pattern']))}")
        return "str", kwargs

    if schema_type == "integer":
        if "minimum" in schema:
            kwargs.append(f"ge={int(schema['minimum'])}")
        if "maximum" in schema:
            kwargs.append(f"le={int(schema['maximum'])}")
        return "int", kwargs

    if schema_type == "number":
        if "minimum" in schema:
            kwargs.append(f"ge={schema['minimum']}")
        if "maximum" in schema:
            kwargs.append(f"le={schema['maximum']}")
        return "float", kwargs

    if schema_type == "boolean":
        return "bool", kwargs

    if schema_type == "array":
        items = schema.get("items")
        if not isinstance(items, dict):
            raise ValueError(f"Array schema must specify dict 'items': {schema}")
        item_type, _ = py_type_expr(items, defs)
        return f"list[{item_type}]", kwargs

    if schema_type == "object":
        if schema.get("additionalProperties") is True:
            return "dict[str, Any]", kwargs
        raise ValueError(f"Inline object without additionalProperties=true: {schema}")

    raise ValueError(f"Unsupported property schema for Python generation: {schema}")


def render_python(ordered: list[SchemaDef], defs: dict[str, SchemaDef]) -> str:
    """Render deterministic Pydantic v2 module."""
    lines: list[str] = [
        f'"""\n{HEADER_COMMENT}\n"""',
        "",
        "from __future__ import annotations",
        "",
        "from enum import StrEnum",
        "from typing import Annotated, Any, Literal, Union",
        "",
        "from pydantic import AwareDatetime, BaseModel, ConfigDict, Field",
        "",
        'SCHEMA_VERSION: Literal["1.0.0"] = "1.0.0"',
        "",
    ]

    for item in ordered:
        schema = item.schema
        name = item.name

        if "enum" in schema:
            lines.append(f"class {name}(StrEnum):")
            if desc := schema.get("description"):
                lines.append(f'    """{desc}"""')
            for member in schema["enum"]:
                key = str(member).upper().replace(".", "_").replace("-", "_")
                lines.append(f"    {key} = {py_escape_str(str(member))}")
            lines.extend(["", ""])
            continue

        if "oneOf" in schema:
            variants = [resolve_ref_name(v["$ref"]) for v in schema["oneOf"]]
            discriminator = schema.get("discriminator", {}).get("propertyName")
            joined = ",\n        ".join(variants)
            union_block = f"Union[\n        {joined},\n    ]"
            if discriminator:
                lines.append(
                    f"{name} = Annotated[\n"
                    f"    {union_block},\n"
                    f'    Field(discriminator="{discriminator}"),\n'
                    f"]"
                )
            else:
                lines.append(f"{name} = {union_block}")
            lines.extend(["", ""])
            continue

        if "const" in schema and schema.get("type") == "string":
            lines.append(f"{name} = Literal[{py_escape_str(str(schema['const']))}]")
            lines.extend(["", ""])
            continue

        if schema.get("type") == "string":
            constraints: list[str] = []
            if schema.get("format") == "date-time":
                lines.append(f"{name} = AwareDatetime")
            else:
                if "minLength" in schema:
                    constraints.append(f"min_length={int(schema['minLength'])}")
                if "maxLength" in schema:
                    constraints.append(f"max_length={int(schema['maxLength'])}")
                if "pattern" in schema:
                    constraints.append(f"pattern={py_escape_str(str(schema['pattern']))}")
                if constraints:
                    lines.append(
                        f"{name} = Annotated[str, Field({', '.join(constraints)})]"
                    )
                else:
                    lines.append(f"{name} = str")
            lines.extend(["", ""])
            continue

        if schema.get("type") == "object" and schema.get("additionalProperties") is True:
            lines.append(f"{name} = dict[str, Any]")
            lines.extend(["", ""])
            continue

        if schema.get("type") == "object":
            lines.append(f"class {name}(BaseModel):")
            if desc := schema.get("description"):
                lines.append(f'    """{desc}"""')
            lines.append("")
            lines.append('    model_config = ConfigDict(extra="forbid")')
            lines.append("")
            required = set(schema.get("required", []))
            props: dict[str, Any] = schema.get("properties", {})
            for prop_name, prop_schema in props.items():
                py_t, field_kwargs = py_type_expr(prop_schema, defs)
                is_req = prop_name in required
                if not is_req and not py_t.endswith("| None"):
                    py_t = f"{py_t} | None"
                if not is_req:
                    field_kwargs = ["default=None", *field_kwargs]
                if field_kwargs:
                    lines.append(
                        f"    {prop_name}: {py_t} = Field({', '.join(field_kwargs)})"
                    )
                else:
                    lines.append(f"    {prop_name}: {py_t}")
            lines.extend(["", ""])
            continue

        raise ValueError(f"Unsupported top-level definition '{name}': {schema}")

    exported = [item.name for item in ordered]
    lines.append("__all__ = [")
    lines.append('    "SCHEMA_VERSION",')
    for sym in exported:
        lines.append(f'    "{sym}",')
    lines.append("]")
    lines.append("")
    return "\n".join(lines)


def ts_zod_expr(schema: dict[str, Any]) -> str:
    """Convert a property JSON Schema to a Zod v4 expression."""
    if "$ref" in schema:
        return f"{resolve_ref_name(schema['$ref'])}Schema"

    nullable_pair = unwrap_nullable_anyof(schema)
    if nullable_pair is not None:
        inner_schema, _ = nullable_pair
        return f"{ts_zod_expr(inner_schema)}.nullable()"

    if "const" in schema:
        return f"z.literal({json.dumps(schema['const'])})"

    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        if len(schema_type) == 2 and "null" in schema_type:
            primary = next(t for t in schema_type if t != "null")
            return f"{ts_zod_expr({**schema, 'type': primary})}.nullable()"
        raise ValueError(f"Unsupported type union for TS: {schema_type}")

    if schema_type == "string":
        if schema.get("format") == "date-time":
            return "z.iso.datetime({ offset: true })"
        expr = "z.string()"
        if "minLength" in schema:
            expr += f".min({int(schema['minLength'])})"
        if "maxLength" in schema:
            expr += f".max({int(schema['maxLength'])})"
        if "pattern" in schema:
            expr += f".regex(new RegExp({json.dumps(str(schema['pattern']))}))"
        return expr

    if schema_type == "integer":
        expr = "z.number().int()"
        if "minimum" in schema:
            expr += f".min({int(schema['minimum'])})"
        if "maximum" in schema:
            expr += f".max({int(schema['maximum'])})"
        return expr

    if schema_type == "number":
        expr = "z.number()"
        if "minimum" in schema:
            expr += f".min({schema['minimum']})"
        if "maximum" in schema:
            expr += f".max({schema['maximum']})"
        return expr

    if schema_type == "boolean":
        return "z.boolean()"

    if schema_type == "array":
        items = schema.get("items")
        if not isinstance(items, dict):
            raise ValueError(f"Array schema must specify dict 'items': {schema}")
        return f"z.array({ts_zod_expr(items)})"

    if schema_type == "object":
        if schema.get("additionalProperties") is True:
            return "z.record(z.string(), z.unknown())"
        raise ValueError(f"Inline object without additionalProperties=true: {schema}")

    raise ValueError(f"Unsupported property schema for TS generation: {schema}")


def render_typescript(ordered: list[SchemaDef]) -> str:
    """Render deterministic Zod v4 + TypeScript definitions."""
    lines: list[str] = [
        "/*",
        *[f" * {line}" for line in HEADER_COMMENT.splitlines()],
        " */",
        "",
        'import { z } from "zod";',
        "",
        'export const SCHEMA_VERSION = "1.0.0" as const;',
        "",
    ]

    for item in ordered:
        name = item.name
        schema = item.schema
        schema_var = f"{name}Schema"

        if "enum" in schema:
            members = ", ".join(json.dumps(str(m)) for m in schema["enum"])
            lines.append(f"export const {schema_var} = z.enum([{members}]);")
            lines.append(f"export type {name} = z.infer<typeof {schema_var}>;")
            lines.append("")
            continue

        if "oneOf" in schema:
            variants = ", ".join(
                f"{resolve_ref_name(v['$ref'])}Schema" for v in schema["oneOf"]
            )
            discriminator = schema.get("discriminator", {}).get("propertyName")
            if discriminator:
                lines.append(
                    f"export const {schema_var} = z.discriminatedUnion("
                    f"{json.dumps(discriminator)}, [{variants}]);"
                )
            else:
                lines.append(f"export const {schema_var} = z.union([{variants}]);")
            lines.append(f"export type {name} = z.infer<typeof {schema_var}>;")
            lines.append("")
            continue

        if "const" in schema and schema.get("type") == "string":
            lines.append(
                f"export const {schema_var} = z.literal({json.dumps(schema['const'])});"
            )
            lines.append(f"export type {name} = z.infer<typeof {schema_var}>;")
            lines.append("")
            continue

        if schema.get("type") == "string":
            lines.append(f"export const {schema_var} = {ts_zod_expr(schema)};")
            lines.append(f"export type {name} = z.infer<typeof {schema_var}>;")
            lines.append("")
            continue

        if schema.get("type") == "object" and schema.get("additionalProperties") is True:
            lines.append(
                f"export const {schema_var} = z.record(z.string(), z.unknown());"
            )
            lines.append(f"export type {name} = z.infer<typeof {schema_var}>;")
            lines.append("")
            continue

        if schema.get("type") == "object":
            required = set(schema.get("required", []))
            props: dict[str, Any] = schema.get("properties", {})
            lines.append(f"export const {schema_var} = z.strictObject({{")
            for prop_name, prop_schema in props.items():
                z_expr = ts_zod_expr(prop_schema)
                if prop_name not in required:
                    z_expr = f"{z_expr}.optional()"
                lines.append(f"  {prop_name}: {z_expr},")
            lines.append("});")
            lines.append(f"export type {name} = z.infer<typeof {schema_var}>;")
            lines.append("")
            continue

        raise ValueError(f"Unsupported top-level definition '{name}': {schema}")

    return "\n".join(lines)


def write_or_check(path: Path, content: str, check_only: bool) -> bool:
    if check_only:
        if not path.exists():
            print(f"MISSING generated contract file: {path}", file=sys.stderr)
            return False
        existing = path.read_text(encoding="utf-8")
        if existing != content:
            print(
                f"OUT-OF-DATE contract file: {path}. Run `pnpm contracts:generate`.",
                file=sys.stderr,
            )
            return False
        return True

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify generated files match schemas without modifying disk.",
    )
    args = parser.parse_args()

    defs = load_definitions()
    ordered = topo_sort(defs)
    py_content = render_python(ordered, defs)
    ts_content = render_typescript(ordered)

    ok_py = write_or_check(PYTHON_OUT, py_content, args.check)
    ok_ts = write_or_check(TS_OUT, ts_content, args.check)
    if not (ok_py and ok_ts):
        return 1

    action = "Verified" if args.check else "Generated"
    print(f"{action} {len(ordered)} contract definitions -> {PYTHON_OUT.name}, {TS_OUT.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
