"""Helpers for validating Pydantic model fields independently."""

from typing import Any

from pydantic import BaseModel, ValidationError


def valid_model_fields(
    model: type[BaseModel], data: dict[str, Any], names: tuple[str, ...]
) -> dict[str, Any]:
    """Return valid supplied values for selected model fields."""
    valid: dict[str, Any] = {}
    for name in names:
        field = model.model_fields[name]
        for key in {name, field.alias or name}:
            if key not in data:
                continue
            try:
                model.model_validate({key: data[key]})
            except ValidationError:
                continue
            valid[key] = data[key]
    return valid
