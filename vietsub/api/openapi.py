"""An OpenAPI description of the local API, generated from the Flask route table.

The document lists every ``/api/`` path with its methods, path parameters and the
token header. A request body is described where the route declares one
(``vietsub.api.accepts.accepts``); response bodies are not described.
"""
from __future__ import annotations

import re
from typing import Any, Protocol

from vietsub.api.schema import body_of

AUTH_HEADER = "X-VietSub-Token"
_PARAMETER = re.compile(r"<(?:(?P<converter>[^:<>]+):)?(?P<name>[^<>]+)>")
_TAGS = (("/api/editor", "Auto Edit"), ("/api/uploader", "Publish Hub"), ("/api/v4", "Studio v4"))
_IGNORED_METHODS = frozenset({"HEAD", "OPTIONS"})
_DESCRIPTION = (
    "Local control plane of the VietSub Studio desktop app. It listens on loopback only. "
    f"Every request needs the per-launch token in the {AUTH_HEADER} header; requests that change "
    "state must send a JSON body. Request bodies are described where a route declares their shape; "
    "response bodies are not described here."
)


class _Rule(Protocol):
    rule: str
    endpoint: str
    methods: set[str] | None


class _UrlMap(Protocol):
    def iter_rules(self) -> Any: ...


class _FlaskApp(Protocol):
    url_map: _UrlMap
    view_functions: dict[str, Any]


def _summary(view: Any, endpoint: str) -> str:
    doc = (getattr(view, "__doc__", None) or "").strip()
    return doc.splitlines()[0].rstrip(".") if doc else endpoint.rsplit(".", 1)[-1].replace("_", " ").capitalize()


def _tag(path: str) -> str:
    return next((tag for prefix, tag in _TAGS if path.startswith(prefix)), "VietSub")


def build_document(flask_app: _FlaskApp, version: str) -> dict[str, Any]:
    """The OpenAPI 3.1 document for the ``/api/`` routes currently registered on ``flask_app``."""
    paths: dict[str, dict[str, Any]] = {}
    rules: list[_Rule] = sorted((rule for rule in flask_app.url_map.iter_rules() if rule.rule.startswith("/api/")),
                                key=lambda rule: (rule.rule, rule.endpoint))
    # One view function can serve several paths; its operations then need the path in their id.
    shared = {rule.endpoint for rule in rules if sum(other.endpoint == rule.endpoint for other in rules) > 1}
    for rule in rules:
        path = _PARAMETER.sub(lambda match: "{" + match.group("name") + "}", rule.rule)
        parameters = [
            {"name": match.group("name"), "in": "path", "required": True,
             "schema": {"type": "integer" if match.group("converter") == "int" else "string"}}
            for match in _PARAMETER.finditer(rule.rule)
        ]
        view = flask_app.view_functions.get(rule.endpoint)
        for method in sorted((rule.methods or set()) - _IGNORED_METHODS):
            name = rule.endpoint.replace(".", "_")
            if rule.endpoint in shared:
                name += "_" + re.sub(r"[^a-z0-9]+", "_", path.lower()).strip("_")
            operation: dict[str, Any] = {
                "operationId": f"{name}_{method.lower()}",
                "summary": _summary(view, rule.endpoint),
                "tags": [_tag(path)],
                "responses": {"default": {"description": "JSON result, or a JSON object with an \"error\" message."}},
            }
            if parameters:
                operation["parameters"] = parameters
            body = body_of(view, method)
            if body is not None:
                operation["requestBody"] = {"required": True,
                                            "content": {"application/json": {"schema": body.json_schema()}}}
            paths.setdefault(path, {})[method.lower()] = operation
    return {
        "openapi": "3.1.0",
        "info": {"title": "VietSub Studio local API", "version": version, "description": _DESCRIPTION},
        "servers": [{"url": "http://127.0.0.1:5000",
                     "description": "--server mode. The desktop window serves the same API on a random loopback port."}],
        "security": [{"apiToken": []}],
        "components": {"securitySchemes": {"apiToken": {"type": "apiKey", "in": "header", "name": AUTH_HEADER}}},
        "tags": [{"name": name} for name in ("VietSub", "Auto Edit", "Publish Hub", "Studio v4")],
        "paths": dict(sorted(paths.items())),
    }
