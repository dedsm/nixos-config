"""A small JSON Schema checker for the CLI's JSON contracts (stdlib only).

Supports exactly the keywords the contracts use: `type` (a name or a list of
names), `required`, `enum`, `properties` and `items`. Any other keyword in a
schema is an error, so a contract can never rely on a rule this checker
silently ignores.
"""

from __future__ import annotations

SUPPORTED = {"type", "required", "enum", "properties", "items",
             "$schema", "$id", "title", "description"}

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def check(instance, schema: dict, path: str = "$") -> list:
    """Every violation of `schema` by `instance`, as "path: message" strings."""
    errors = []
    unknown = set(schema) - SUPPORTED
    if unknown:
        return [f"{path}: schema uses unsupported keyword(s) {sorted(unknown)}"]
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        bad = [n for n in names if n not in _TYPES]
        if bad:
            return [f"{path}: schema names unknown type(s) {bad}"]
        if not any(_TYPES[n](instance) for n in names):
            errors.append(f"{path}: expected {'/'.join(names)}, got {type(instance).__name__}")
            return errors
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: {instance!r} not in {schema['enum']!r}")
    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path}: missing required key {key!r}")
        for key, sub in schema.get("properties", {}).items():
            if key in instance:
                errors.extend(check(instance[key], sub, f"{path}.{key}"))
    if isinstance(instance, list) and "items" in schema:
        for i, item in enumerate(instance):
            errors.extend(check(item, schema["items"], f"{path}[{i}]"))
    return errors


def main(argv: list) -> int:
    """`schemacheck.py SCHEMA [INSTANCE]` (the instance from stdin without one):
    print `ok` (exit 0) or each violation (exit 1)."""
    import json
    import sys

    if len(argv) not in (2, 3):
        print("usage: schemacheck.py SCHEMA.json [INSTANCE.json]  (else the instance on stdin)",
              file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as f:
        schema = json.load(f)
    try:
        if len(argv) == 3:
            with open(argv[2], encoding="utf-8") as f:
                instance = json.load(f)
        else:
            instance = json.load(sys.stdin)
    except ValueError as e:
        print(f"$: not JSON: {e}")
        return 1
    errors = check(instance, schema)
    if not errors:
        print("ok")
        return 0
    for line in errors:
        print(line)
    return 1


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv))
