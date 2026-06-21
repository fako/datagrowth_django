from copy import deepcopy
from typing import Any

from pydantic import ValidationError

INTERNAL_FIELDS = {"args", "kwargs"}


def public_json_schema(validator: type) -> dict[str, Any]:
    schema = deepcopy(validator.model_json_schema())
    properties = schema.get("properties", {})
    for field_name in INTERNAL_FIELDS:
        properties.pop(field_name, None)
    hidden_fields = {
        name for name, definition in properties.items()
        if definition.get("hidden") is True
    }
    for field_name in hidden_fields:
        properties.pop(field_name, None)
    schema["properties"] = properties
    schema["required"] = [
        name for name in schema.get("required", [])
        if name not in INTERNAL_FIELDS and name not in hidden_fields
    ]
    schema["field_order"] = [
        name for name in validator.model_fields if name in properties
    ]
    return schema


def validation_errors(error: ValidationError) -> dict[str, list[str]]:
    errors: dict[str, list[str]] = {}
    for item in error.errors(include_url=False):
        location = [str(part) for part in item.get("loc", ()) if str(part) not in INTERNAL_FIELDS]
        field = ".".join(location) if location else "__all__"
        errors.setdefault(field, []).append(item["msg"])
    return errors


def form_fields(schema: dict[str, Any], values: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    values = values or {}
    required = set(schema.get("required", []))
    properties = schema.get("properties", {})
    fields: list[dict[str, Any]] = []
    for name in _field_names(schema):
        raw_definition = properties[name]
        definition = _resolve_nullable(raw_definition)
        enum = definition.get("enum")
        field_type = definition.get("type", "string")
        input_type = "text"
        if definition.get("format") == "password" or definition.get("writeOnly"):
            input_type = "password"
        elif definition.get("format") == "email":
            input_type = "email"
        elif definition.get("format") in {"uri", "url"}:
            input_type = "url"
        elif field_type in {"integer", "number"}:
            input_type = "number"
        elif field_type == "boolean":
            input_type = "checkbox"
        fields.append(
            {
                "name": name,
                "title": definition.get("title", name.replace("_", " ").title()),
                "description": definition.get("description", ""),
                "required": name in required,
                "input_type": input_type,
                "enum": enum,
                "value": values.get(name, definition.get("default", "")),
                "step": "any" if field_type == "number" else None,
            }
        )
    return fields


def coerce_form_data(schema: dict[str, Any], data: Any) -> dict[str, Any]:
    values: dict[str, Any] = {}
    properties = schema.get("properties", {})
    for name in _field_names(schema):
        raw_definition = properties[name]
        definition = _resolve_nullable(raw_definition)
        field_type = definition.get("type", "string")
        if field_type == "boolean":
            values[name] = name in data
            continue
        raw_value = data.get(name)
        if raw_value == "" and name not in schema.get("required", []):
            values[name] = None
        elif raw_value is not None:
            values[name] = raw_value
    return values


def _field_names(schema: dict[str, Any]) -> list[str]:
    properties = schema.get("properties", {})
    order = schema.get("field_order")
    if order:
        return [name for name in order if name in properties]
    return sorted(properties)


def _resolve_nullable(definition: dict[str, Any]) -> dict[str, Any]:
    alternatives = definition.get("anyOf")
    if not alternatives:
        return definition
    concrete = next(
        (candidate for candidate in alternatives if candidate.get("type") != "null"),
        {},
    )
    merged = dict(definition)
    merged.pop("anyOf", None)
    merged.update(concrete)
    return merged
