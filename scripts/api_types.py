"""Writes web/src/api-types.ts from the models in nheww/web/wire.py, so that the web app cannot be
built on a shape the program does not send. With --check, only says whether the file is current."""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path
from typing import Any

from pydantic.json_schema import models_json_schema

from nheww.web import wire

TARGET = Path(__file__).parents[1] / "web" / "src" / "api-types.ts"
PLAIN = {"string": "string", "integer": "number", "number": "number", "boolean": "boolean", "null": "null"}


def typescript(schema: dict[str, Any]) -> str:
    if "$ref" in schema:
        return schema["$ref"].rpartition("/")[2]
    if "const" in schema or "enum" in schema:
        return " | ".join(json.dumps(v, ensure_ascii=False) for v in schema.get("enum", [schema.get("const")]))
    if "anyOf" in schema:
        return " | ".join(typescript(option) for option in schema["anyOf"])
    if schema.get("type") == "array":
        return f"Array<{typescript(schema['items'])}>"
    return PLAIN[schema["type"]]  # a KeyError here is a shape this script has to learn


def generate() -> str:
    models = [
        model
        for _, model in inspect.getmembers(wire, inspect.isclass)
        if issubclass(model, wire.Wire) and model is not wire.Wire
    ]
    _, schema = models_json_schema([(m, "serialization") for m in models])
    out = ["// Made by `make types` from src/nheww/web/wire.py. Do not edit.", ""]
    for name, shape in sorted(schema["$defs"].items()):
        out.append(f"export interface {name} {{")
        required = shape.get("required", [])
        for field, kind in shape["properties"].items():
            out.append(f"  {field}{'' if field in required else '?'}: {typescript(kind)};")
        out += ["}", ""]
    return "\n".join(out)


if __name__ == "__main__":
    text = generate()
    if "--check" not in sys.argv:
        TARGET.write_text(text, encoding="utf-8")
    elif not TARGET.exists() or TARGET.read_text(encoding="utf-8") != text:
        sys.exit("web/src/api-types.ts is not what wire.py says: run `make types`.")
