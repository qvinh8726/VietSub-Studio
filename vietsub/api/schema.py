"""Declared shapes of JSON request bodies.

A route says which fields its body may carry and of which JSON type. ``accepts`` checks
that before the route runs and answers 400 with the field's name, and the OpenAPI
document shows the same shape. Rules that depend on the app's state or on several fields
stay in the route: this layer only knows types, choices and lengths.
"""
from __future__ import annotations

import functools
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple, TypeVar, cast

from flask import jsonify, request

_KINDS: Mapping[str, tuple[str, str]] = {
    # kind -> (how the error message names it, how an array names its elements)
    "string": ("chuỗi", "chuỗi"), "boolean": ("true hoặc false", "true hoặc false"),
    "integer": ("số nguyên", "số nguyên"), "number": ("số", "số"),
    "object": ("đối tượng JSON", "đối tượng JSON"), "array": ("danh sách", "danh sách"), "any": ("", ""),
}
View = TypeVar("View", bound=Callable[..., Any])


def _is(kind: str, value: object) -> bool:
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    return True


@dataclass(frozen=True)
class Field:
    """One field of a body: its JSON type and the simple limits that do not need the app's state."""

    kind: str
    required: bool = False
    nullable: bool = False
    choices: tuple[str, ...] = ()
    max_length: int | None = None
    items: str | None = None

    def __post_init__(self) -> None:
        if self.kind not in _KINDS or (self.items is not None and (self.kind != "array" or self.items not in _KINDS
                                                                    or self.items == "array")):
            raise ValueError(f"Unknown field declaration: {self.kind!r} / {self.items!r}")
        if (self.choices or self.max_length is not None) and self.kind != "string":
            raise ValueError("choices and max_length belong to string fields")

    def json_schema(self) -> dict[str, Any]:
        if self.kind == "any":
            return {}
        result: dict[str, Any] = {"type": [self.kind, "null"] if self.nullable else self.kind}
        if self.choices:
            result["enum"] = [*self.choices, None] if self.nullable else list(self.choices)
        if self.max_length is not None:
            result["maxLength"] = self.max_length
        if self.items is not None:
            result["items"] = {} if self.items == "any" else {"type": self.items}
        return result


class Problem(NamedTuple):
    field: str
    message: str


@dataclass(frozen=True)
class Body:
    """The fields of a JSON object body. ``closed`` refuses fields that are not declared;
    ``message`` replaces the wording of every problem (for routes with their own sentence)."""

    fields: Mapping[str, Field]
    closed: bool = False
    message: str = ""

    def _problem(self, value: Mapping[str, object]) -> Problem | None:
        for name, field in self.fields.items():
            if name not in value:
                if field.required:
                    return Problem(name, f"Thiếu trường bắt buộc '{name}'.")
                continue
            item = value[name]
            if item is None and field.nullable:
                continue
            if not _is(field.kind, item):
                return Problem(name, f"Trường '{name}' phải là {_KINDS[field.kind][0]}.")
            if field.items is not None and not all(_is(field.items, entry) for entry in cast("list[object]", item)):
                return Problem(name, f"Mỗi phần tử của '{name}' phải là {_KINDS[field.items][1]}.")
            if field.choices and item not in field.choices:
                return Problem(name, f"Trường '{name}' chỉ nhận: {', '.join(field.choices)}.")
            if field.max_length is not None and len(cast("str", item)) > field.max_length:
                return Problem(name, f"Trường '{name}' dài quá {field.max_length} ký tự.")
        if self.closed:
            for name in value:
                if name not in self.fields:
                    return Problem(name, f"Trường không được hỗ trợ: '{name}'.")
        return None

    def problem(self, value: Mapping[str, object]) -> Problem | None:
        """The first thing wrong with ``value``, or None when it fits."""
        found = self._problem(value)
        return Problem(found.field, self.message) if found is not None and self.message else found

    def json_schema(self) -> dict[str, Any]:
        result: dict[str, Any] = {"type": "object",
                                  "properties": {name: field.json_schema() for name, field in self.fields.items()}}
        required = [name for name, field in self.fields.items() if field.required]
        if required:
            result["required"] = required
        if self.closed:
            result["additionalProperties"] = False
        return result


def accepts(body: Body, *, methods: tuple[str, ...] = ("POST",)) -> Callable[[View], View]:
    """Check the JSON object body of a route against ``body`` for the given methods.

    A body that is not a JSON object is left to the route, which already answers that
    case in its own words.
    """
    def decorate(view: View) -> View:
        @functools.wraps(view)
        def checked(*args: Any, **kwargs: Any) -> Any:
            if request.method in methods:
                data: object = request.get_json(silent=True)
                if isinstance(data, dict):
                    problem = body.problem(cast("dict[str, object]", data))
                    if problem is not None:
                        # A route with its own sentence keeps its old answer exactly; the others name the field.
                        answer = {"error": problem.message} if body.message else {"error": problem.message,
                                                                                    "field": problem.field}
                        return jsonify(answer), 400
            return view(*args, **kwargs)

        checked.__request_bodies__ = dict.fromkeys(methods, body)  # type: ignore[attr-defined]
        return cast("View", checked)
    return decorate


def body_of(view: object, method: str) -> Body | None:
    """The body a view declared for ``method``, if any."""
    declared = cast("dict[str, Body]", getattr(view, "__request_bodies__", {}))
    return declared.get(method.upper())
