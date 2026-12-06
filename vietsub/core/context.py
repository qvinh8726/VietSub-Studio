"""The explicit surface a feature API may use from the application that hosts it."""
from __future__ import annotations

import functools
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from vietsub.core.providers import ProviderRegistry


class AppContext(Protocol):
    """What EditorAPI and UploaderAPI need from the host application, and nothing else.

    Members are read when they are used and never cached by the consumer: the host
    may change a setting, rotate the API token or (in tests) replace a function,
    and the next access sees the new value.
    """

    # Paths and identity
    config_dir: str
    resource_dir: str
    api_token: str
    flask_app: Any

    # Coordination shared with the VietSub queue. Lock order: operation_admission_lock,
    # then queue_state_lock, then a manifest or preview lock.
    operation_admission_lock: Any
    queue_state_lock: Any
    workflow_lock: Any
    preview_lock: Any
    config_write_lock: Any
    update_install_lock: Any
    shutdown_event: Any
    cancel_event: Any
    workflow_context: Any
    current_job_id: str | None
    prefetch_job_id: str | None

    # Logging and external tools
    log: Callable[..., Any]
    ffmpeg: Callable[[], str | None]
    ffprobe: Callable[[], str | None]
    browser_executable: Callable[..., str | None]
    browser_automation: Callable[..., Any]

    # Settings and secrets
    load_config: Callable[[], dict[str, Any]]
    save_config: Callable[[dict[str, Any]], None]
    protect_secret: Callable[[str], str]
    unprotect_secret: Callable[[str], str]

    # Projects produced by the VietSub workspace
    project_for_job: Callable[..., Any]
    project_handoff_payload: Callable[..., Any]
    project_geometry_fallback: Callable[..., Any]
    validate_project_result: Callable[..., Any]
    validate_local_mp4: Callable[..., Any]
    read_text_file: Callable[..., str]

    # Translation backends
    translation_runtime_config: Callable[..., dict[str, Any]]
    call_translation_api: Callable[..., Any]
    request_translation_completion: Callable[..., Any]
    request_notebook: Callable[..., Any]
    translation_api_error: type[Exception]

    # Resource cleanup helpers
    close_quietly: Callable[..., Any]
    close_in_background: Callable[..., Any]

    # OCR and translation backends by kind and id
    providers: ProviderRegistry

    # The other feature APIs; None until the host has registered them.
    editor_api: Any
    uploader_api: Any


CONTEXT_MEMBERS = frozenset(AppContext.__annotations__)


class LateBoundContext:
    """An AppContext whose members are looked up in a namespace every time they are read.

    ``members`` maps each context member to a name in ``namespace`` (normally the
    host module's globals). The mapping must cover exactly the members of
    AppContext, and a name outside it is not reachable, which keeps the dependency
    surface of the feature APIs explicit.
    """

    __slots__ = ("_members", "_namespace")

    def __init__(self, namespace: Mapping[str, Any], members: Mapping[str, str]) -> None:
        unknown = sorted(set(members) - CONTEXT_MEMBERS)
        unmapped = sorted(CONTEXT_MEMBERS - set(members))
        if unknown or unmapped:
            raise ValueError(f"AppContext mapping mismatch: unknown {unknown}, unmapped {unmapped}")
        self._namespace = namespace
        self._members = dict(members)

    def __getattr__(self, name: str) -> Any:
        try:
            target = self._members[name]
        except KeyError:
            raise AttributeError(f"AppContext has no member {name!r}") from None
        try:
            return self._namespace[target]
        except KeyError:
            raise AttributeError(f"The host does not define {target!r} (AppContext.{name}) yet") from None

    def undefined(self) -> list[str]:
        """Mapped host names that do not exist; empty once the host has finished starting."""
        return sorted(target for target in self._members.values() if target not in self._namespace)


class HostNamespace:
    """The hosting module's globals, for code that moved out of that module.

    ``host.name`` reads the host's module-level ``name`` when the line runs and
    ``host.name = value`` rebinds it: the same thing a global lookup or a ``global``
    assignment did while the code still lived in the host module. A function the host
    (or a test) replaces is therefore the one the next call uses. Code written for a
    feature API should take an ``AppContext`` instead; this is for the routes and the
    orchestration that were part of the host and still share its state.
    """

    __slots__ = ("_namespace",)

    _namespace: dict[str, Any] | None

    def __init__(self) -> None:
        object.__setattr__(self, "_namespace", None)

    def bind(self, namespace: dict[str, Any]) -> None:
        """Attach the host's ``globals()`` before any moved code runs. One process has one host."""
        current: dict[str, Any] | None = object.__getattribute__(self, "_namespace")
        if current is not None and current is not namespace:
            raise RuntimeError("The host namespace is already bound to another module.")
        object.__setattr__(self, "_namespace", namespace)

    def _bound(self) -> dict[str, Any]:
        namespace: dict[str, Any] | None = object.__getattribute__(self, "_namespace")
        if namespace is None:
            raise RuntimeError("The host application is not bound yet (HOST.bind was not called).")
        return namespace

    def late_decorator(self, name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """The host's decorator ``name``, looked up and applied on every call.

        A moved function is defined when its module is imported, which is before the
        host has defined its decorators; this keeps the decoration and defers the lookup.
        """
        def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
            @functools.wraps(function)
            def run(*args: Any, **kwargs: Any) -> Any:
                return self._bound()[name](function)(*args, **kwargs)
            return run
        return decorate

    def __getattr__(self, name: str) -> Any:
        try:
            return self._bound()[name]
        except KeyError:
            raise AttributeError(f"The host does not define {name!r}") from None

    def __setattr__(self, name: str, value: Any) -> None:
        self._bound()[name] = value


#: The application module binds this to its globals when it is imported (see app.py).
HOST = HostNamespace()
