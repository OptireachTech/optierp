"""Personal data on the hand-written routes: masked the way the metadata engine masks it.

docs/RBAC_SIMULATION_2026-12-29.md, F2. ``/registry/*`` hides a personal (``pii``) or
restricted field from a caller whose roles lack ``can_read_pii`` / ``can_read_restricted`` on
the doctype (``app/services/registry.py``); every other route returned everything. This does
the same for them, driven by the tags the schemas already carry (``pii_field()`` /
``restricted_field()``, ``app/core/sensitivity.py``):

* **Answers.** A route's response model is walked once for tagged fields. When the caller is
  not cleared for a tier, those fields of a 2xx JSON answer go out as null (a list as ``[]``).
  ``FieldMaskingMiddleware`` does this after the handler, so nothing inside the request (a
  service dumping a schema to store it, an email being built) ever sees a masked value.
* **Saves.** On a route whose body carries tagged fields, an empty value (null or "") for a
  field the caller cannot see is dropped before the body is read: a form shown the field
  masked sends that null back, and it must leave the stored value alone (the F1 rule in
  ``app/services/registry.py``). A value the caller types is still taken.

Clearance comes from the route's permission dependency: ``require_permission`` /
``require_any_permission`` call ``note_clearance`` once the permission is granted. A route
without one (signing in, your own profile, owner-only screens, links sent by email) is not
masked; ``tests/unit/test_field_masking.py`` lists those and fails on a new one.

**Plain dicts.** Tags live on models, so an answer built as a plain dict carries none. Three
ways to say which of its keys are personal, without changing what the route returns:

* ``@masked_as(Keys)`` on a route that answers a dict (or a list of them): ``Keys`` is a model
  whose tagged fields name the personal keys. Only its tags are read; the answer keeps its shape.
* ``Annotated[list[dict[str, Any]], MaskedAs(Keys)]`` on a model field that holds plain dicts.
* ``@masked_in_route`` on a route that masks its own answer, because the clearance depends on
  what is asked for (one route serves every statutory register): ``mask_with`` / ``strip_with``.

``tests/unit/test_field_masking.py`` fails on a route guarded by a doctype that holds personal
data whose answer can carry a plain dict that none of these covers, unless it is listed there
with the reason it carries no personal data.
"""

from __future__ import annotations

import json
import typing
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from app.core.sensitivity import declared_sensitivity

Clearance = tuple[bool, bool]  # (can_read_pii, can_read_restricted)
TIERS = ("pii", "restricted")
_STATE_KEY = "field_masking"


# --- what a model carries --------------------------------------------------------------------


@dataclass(eq=False)
class MaskNode:
    """The tagged fields of one JSON object shape: ``tiers`` at this level; ``children`` for
    nested objects (or lists of them) and ``maps`` for ``dict[str, Model]`` fields, each a tuple
    of alternatives (a union field). A node can point back at itself (a tree of accounts), so
    it is applied to data, never flattened."""

    tiers: dict[str, str] = field(default_factory=dict)
    children: dict[str, tuple[MaskNode, ...]] = field(default_factory=dict)
    maps: dict[str, tuple[MaskNode, ...]] = field(default_factory=dict)


Nodes = tuple[MaskNode, ...]


@dataclass(frozen=True)
class MaskedAs:
    """``Annotated`` marker for a model field that holds plain dicts (or a list of them):
    ``model``'s tagged fields name the personal keys of each one."""

    model: type[BaseModel]


_ROUTE_MASKS = "__field_masks__"
IN_ROUTE = "in_route"


def masked_as(response: type[BaseModel] | None = None, *, body: type[BaseModel] | None = None):
    """Decorates a route that answers (or takes) plain dicts: ``response`` / ``body`` are models
    whose tagged fields name the personal keys. A list answer is masked item by item."""

    def mark(endpoint):
        setattr(endpoint, _ROUTE_MASKS, (response, body))
        return endpoint

    return mark


def masked_in_route(endpoint):
    """Decorates a route that masks its own answer with ``mask_with`` (and its body with
    ``strip_with``): the middleware leaves it alone and the guard test counts it as covered."""
    setattr(endpoint, _ROUTE_MASKS, IN_ROUTE)
    return endpoint


def route_masks(endpoint: Any) -> tuple[type[BaseModel] | None, type[BaseModel] | None] | str | None:
    return getattr(endpoint, _ROUTE_MASKS, None)


def _models_in(annotation: Any) -> list[type[BaseModel]]:
    """The pydantic models an annotation can hold: ``X``, ``X | None``, ``list[X]``, unions."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    if typing.get_origin(annotation) is dict:
        return []  # see _map_values
    out: list[type[BaseModel]] = []
    for arg in typing.get_args(annotation):
        out.extend(_models_in(arg))
    return out


def _map_values(annotation: Any) -> list[type[BaseModel]]:
    """Models held as the values of a ``dict[str, Model]`` field (possibly optional)."""
    if typing.get_origin(annotation) is dict:
        args = typing.get_args(annotation)
        return _models_in(args[1]) if len(args) == 2 else []
    out: list[type[BaseModel]] = []
    for arg in typing.get_args(annotation):
        out.extend(_map_values(arg))
    return out


def node_for(model: type[BaseModel], _memo: dict[type, MaskNode] | None = None) -> MaskNode:
    memo = {} if _memo is None else _memo
    if model in memo:
        return memo[model]
    node = memo[model] = MaskNode()
    for name, info in model.model_fields.items():
        key = info.serialization_alias or info.alias or name
        tier = declared_sensitivity(info)
        if tier in TIERS:
            node.tiers[key] = tier
            continue  # a tagged field is masked whole, nested or not
        marked = [m.model for m in info.metadata if isinstance(m, MaskedAs)]
        if marked:
            node.children[key] = tuple(node_for(sub, memo) for sub in marked)
            continue
        subs = _models_in(info.annotation)
        if subs:
            node.children[key] = tuple(node_for(sub, memo) for sub in subs)
        map_models = _map_values(info.annotation)
        if map_models:
            node.maps[key] = tuple(node_for(sub, memo) for sub in map_models)
    return node


def nodes_for_annotation(annotation: Any) -> Nodes | None:
    """The nodes for a response or body annotation, or None when nothing in it is tagged."""
    nodes = tuple(node_for(model) for model in _models_in(annotation))
    return nodes if any(carries_tags(n) for n in nodes) else None


def carries_tags(node: MaskNode, _seen: set[int] | None = None) -> bool:
    seen = set() if _seen is None else _seen
    if id(node) in seen:
        return False
    seen.add(id(node))
    if node.tiers:
        return True
    return any(carries_tags(n, seen) for alts in (*node.children.values(), *node.maps.values()) for n in alts)


def tagged_paths(nodes: Nodes, prefix: str = "", _seen: frozenset[int] = frozenset()) -> list[str]:
    """``items.email:pii``-style lines, for tests and messages."""
    out: list[str] = []
    for node in nodes:
        if id(node) in _seen:
            continue
        seen = _seen | {id(node)}
        out += [f"{prefix}{key}:{tier}" for key, tier in node.tiers.items()]
        for key, alts in node.children.items():
            out += tagged_paths(alts, f"{prefix}{key}.", seen)
        for key, alts in node.maps.items():
            out += tagged_paths(alts, f"{prefix}{key}.*.", seen)
    return sorted(set(out))


# --- applying it -------------------------------------------------------------------------------


def hidden_tiers(clearance: Clearance) -> frozenset[str]:
    can_pii, can_restricted = clearance
    return frozenset(t for t, ok in (("pii", can_pii), ("restricted", can_restricted)) if not ok)


def mask(data: Any, nodes: Nodes, hidden: Iterable[str]) -> int:
    """Null every field of ``data`` (parsed JSON) the nodes tag with a hidden tier, in place
    (a list becomes ``[]``). Returns how many values were hidden."""
    hidden = frozenset(hidden)
    return _walk(data, nodes, hidden, strip=False) if hidden else 0


def strip_blanks(data: Any, nodes: Nodes, hidden: Iterable[str]) -> int:
    """Drop, in place, every null or "" value of a field the nodes tag with a hidden tier.
    Returns how many were dropped."""
    hidden = frozenset(hidden)
    return _walk(data, nodes, hidden, strip=True) if hidden else 0


def mask_with(data: Any, model: type[BaseModel], clearance: Clearance) -> int:
    """``mask`` for a route marked ``masked_in_route``: ``data`` is JSON-shaped (a dumped model)."""
    return mask(data, (node_for(model),), hidden_tiers(clearance))


def strip_with(data: Any, model: type[BaseModel], clearance: Clearance) -> int:
    """``strip_blanks`` for a body a ``masked_in_route`` route reads as a plain dict."""
    return strip_blanks(data, (node_for(model),), hidden_tiers(clearance))


def _walk(data: Any, nodes: Nodes, hidden: frozenset[str], *, strip: bool) -> int:
    if isinstance(data, list):
        return sum(_walk(item, nodes, hidden, strip=strip) for item in data)
    if not isinstance(data, dict):
        return 0
    count = 0
    for node in nodes:
        for key, tier in node.tiers.items():
            if tier not in hidden or key not in data:
                continue
            value = data[key]
            if strip:
                if value is None or value == "":
                    del data[key]
                    count += 1
            elif value not in (None, "", [], {}):
                data[key] = [] if isinstance(value, list) else None
                count += 1
        for key, alts in node.children.items():
            if key in data:
                count += _walk(data[key], alts, hidden, strip=strip)
        for key, alts in node.maps.items():
            value = data.get(key)
            if isinstance(value, dict):
                count += sum(_walk(v, alts, hidden, strip=strip) for v in value.values())
    return count


# --- per route ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class RoutePlan:
    response: Nodes | None
    body: Nodes | None

    @property
    def any(self) -> bool:
        return self.response is not None or self.body is not None


_PLANS: dict[int, RoutePlan] = {}


def plan_for(route: Any) -> RoutePlan:
    """What a route returns and accepts that may need masking; computed once per route."""
    key = id(route)
    plan = _PLANS.get(key)
    if plan is None:
        hint = route_masks(getattr(route, "endpoint", None))
        if hint == IN_ROUTE:
            plan = _PLANS[key] = RoutePlan(None, None)
            return plan
        response = nodes_for_annotation(getattr(route, "response_model", None))
        body = None
        dependant = getattr(route, "dependant", None)
        params = list(getattr(dependant, "body_params", None) or [])
        if len(params) == 1 and not getattr(params[0].field_info, "embed", False):
            body = nodes_for_annotation(params[0].field_info.annotation)
        elif params:
            root = MaskNode()
            for param in params:
                child = nodes_for_annotation(param.field_info.annotation)
                if child is not None:
                    root.children[param.alias] = child
            body = (root,) if root.children else None
        if isinstance(hint, tuple):
            hint_response, hint_body = hint
            if hint_response is not None:
                response = nodes_for_annotation(hint_response)
            if hint_body is not None:
                body = nodes_for_annotation(hint_body)
        plan = _PLANS[key] = RoutePlan(response, body)
    return plan


async def note_clearance(request: Any, clearance_for) -> None:
    """Called by the permission dependencies once access is granted. ``clearance_for`` is an
    async callable giving the caller's (pii, restricted) clearance; it is only awaited when the
    route returns or accepts tagged fields, so other routes cost nothing.

    Several permission dependencies on one route: the caller must be cleared under each."""
    route = request.scope.get("route")
    if route is None:
        return
    plan = plan_for(route)
    if not plan.any:
        return
    clearance: Clearance = await clearance_for()
    state = request.scope.setdefault("state", {})
    earlier = state.get(_STATE_KEY)
    if earlier is not None:
        clearance = (earlier[1][0] and clearance[0], earlier[1][1] and clearance[1])
    state[_STATE_KEY] = (plan.response, clearance)
    hidden = hidden_tiers(clearance)
    if hidden and plan.body is not None:
        # FastAPI parsed the JSON body (``Request.json()`` caches it as ``_json``) before the
        # dependencies run and validates it after them, so this edit is what the handler gets.
        # tests/integration/test_field_masking_routes.py fails if that order ever changes.
        body = getattr(request, "_json", None)
        if isinstance(body, (dict, list)):
            strip_blanks(body, plan.body, hidden)


class FieldMaskingMiddleware:
    """Masks a 2xx JSON answer for a caller ``note_clearance`` found not cleared."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Created here, before routing, so every layer below shares this one dict
        # (Starlette's request.state is a view of it).
        state = scope.setdefault("state", {})
        held: dict[str, Any] = {}
        chunks: list[bytes] = []

        async def send_masked(message: dict) -> None:
            if message["type"] == "http.response.start":
                noted = state.get(_STATE_KEY)
                if noted is not None and noted[0] is not None and hidden_tiers(noted[1]) \
                        and 200 <= message["status"] < 300 and _is_json(message):
                    held["start"], held["node"], held["hidden"] = message, noted[0], hidden_tiers(noted[1])
                    return
                await send(message)
                return
            if message["type"] == "http.response.body" and "start" in held:
                chunks.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                body = _masked_body(b"".join(chunks), held["node"], held["hidden"])
                headers = [(k, v) for k, v in held["start"].get("headers", []) if k.lower() != b"content-length"]
                headers.append((b"content-length", str(len(body)).encode("latin-1")))
                await send({**held["start"], "headers": headers})
                await send({"type": "http.response.body", "body": body, "more_body": False})
                held.clear()
                return
            await send(message)

        await self.app(scope, receive, send_masked)


def _is_json(message: dict) -> bool:
    for key, value in message.get("headers", []):
        if key.lower() == b"content-type":
            return value.split(b";")[0].strip().lower() == b"application/json"
    return False


def _masked_body(raw: bytes, nodes: Nodes, hidden: frozenset[str]) -> bytes:
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    if not mask(data, nodes, hidden):
        return raw
    # The encoding FastAPI's JSONResponse uses.
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
