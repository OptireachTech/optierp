"""Personal data on the hand-written routes (app/core/field_masking.py,
docs/RBAC_SIMULATION_2026-12-29.md F2): what a schema carries, how an answer is masked and a
save's blanks dropped, the middleware end to end, and three guards over the real app: every route
that returns or accepts personal data is behind a permission dependency (or listed here with the
reason it needs none), the doctype that guards it is marked sensitive, and a route guarded by such
a doctype that answers plain dicts says which of their keys are personal (or is listed here with
the reason they carry none)."""

from __future__ import annotations

import typing
from typing import Annotated, Any

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.field_masking import (
    IN_ROUTE,
    FieldMaskingMiddleware,
    MaskedAs,
    _map_values,
    _models_in,
    hidden_tiers,
    mask,
    mask_with,
    masked_as,
    masked_in_route,
    node_for,
    nodes_for_annotation,
    note_clearance,
    plan_for,
    route_masks,
    strip_blanks,
    strip_with,
    tagged_paths,
)
from app.core.permission_catalogue import CATALOGUE
from app.core.sensitivity import declared_sensitivity, pii_field, restricted_field, standard_field


class Contact(BaseModel):
    name: str
    email: str | None = pii_field(default=None)
    din: str | None = restricted_field(default=None)
    phones: list[str] = pii_field(default_factory=list)


class Branch(BaseModel):
    """Points back at itself, like a tree of accounts."""

    title: str
    phone: str | None = pii_field(default=None)
    children: list[Branch] = []


class Book(BaseModel):
    code: str = standard_field()
    owner: Contact | None = None
    people: list[Contact] = []
    by_role: dict[str, Contact] = {}
    tree: Branch | None = None
    secret: Contact | None = pii_field(default=None)  # tagged whole: masked as one value


class Plain(BaseModel):
    code: str
    nested: list[dict[str, int]] = []


def _book() -> dict:
    return {
        "code": "A-1",
        "owner": {"name": "Asha", "email": "asha@example.com", "din": "01234567", "phones": ["98"]},
        "people": [{"name": "Ravi", "email": "ravi@example.com", "din": None, "phones": []}],
        "by_role": {"chair": {"name": "Meera", "email": "meera@example.com", "din": "7654321"}},
        "tree": {"title": "root", "phone": "1", "children": [{"title": "leaf", "phone": "2", "children": []}]},
        "secret": {"name": "x", "email": "y"},
    }


# --- what a model carries ------------------------------------------------------------------------


def test_tagged_paths_cover_nesting_lists_maps_and_cycles():
    assert tagged_paths((node_for(Book),)) == [
        "by_role.*.din:restricted", "by_role.*.email:pii", "by_role.*.phones:pii",
        "owner.din:restricted", "owner.email:pii", "owner.phones:pii",
        "people.din:restricted", "people.email:pii", "people.phones:pii",
        "secret:pii", "tree.phone:pii",  # tree.children is Branch again: listed once
    ]


def test_an_untagged_model_needs_no_masking():
    assert nodes_for_annotation(Plain) is None
    assert nodes_for_annotation(list[Plain]) is None
    assert nodes_for_annotation(None) is None
    assert nodes_for_annotation(list[Contact] | None) is not None


def test_hidden_tiers():
    assert hidden_tiers((True, True)) == frozenset()
    assert hidden_tiers((True, False)) == {"restricted"}
    assert hidden_tiers((False, False)) == {"pii", "restricted"}


# --- masking an answer ---------------------------------------------------------------------------


def test_mask_hides_both_tiers_everywhere():
    data = _book()
    count = mask(data, (node_for(Book),), {"pii", "restricted"})
    assert data["owner"] == {"name": "Asha", "email": None, "din": None, "phones": []}
    assert data["people"][0] == {"name": "Ravi", "email": None, "din": None, "phones": []}
    assert data["by_role"]["chair"]["email"] is None and data["by_role"]["chair"]["din"] is None
    assert data["tree"]["phone"] is None and data["tree"]["children"][0]["phone"] is None
    assert data["tree"]["children"][0]["title"] == "leaf"
    assert data["secret"] is None
    assert data["code"] == "A-1"
    # Values already empty are not counted (Ravi's din and phones): 3 + 1 + 2 + 2 + 1.
    assert count == 9


def test_mask_hides_only_the_hidden_tier():
    data = _book()
    mask(data, (node_for(Book),), {"restricted"})
    assert data["owner"]["email"] == "asha@example.com" and data["owner"]["din"] is None
    assert data["by_role"]["chair"]["din"] is None and data["tree"]["phone"] == "1"


def test_mask_with_nothing_hidden_changes_nothing():
    data = _book()
    assert mask(data, (node_for(Book),), set()) == 0
    assert data == _book()


def test_mask_walks_a_list_answer():
    data = [{"name": "a", "email": "a@x"}, {"name": "b", "email": "b@x"}]
    assert mask(data, (node_for(Contact),), {"pii"}) == 2
    assert [row["email"] for row in data] == [None, None]


# --- dropping a save's blanks --------------------------------------------------------------------


def test_strip_blanks_drops_empty_hidden_values_only():
    body = {"name": "", "email": None, "din": "", "phones": [], "owner": {"email": "", "din": "0123"}}
    nodes = (node_for(Contact),)
    assert strip_blanks(body, nodes, {"pii"}) == 1
    # name is not tagged; din is restricted (not hidden here); phones is a list, not blank.
    assert body == {"name": "", "din": "", "phones": [], "owner": {"email": "", "din": "0123"}}


def test_strip_blanks_keeps_what_the_caller_typed():
    body = {"owner": {"name": "A", "email": "new@example.com", "din": None}}
    assert strip_blanks(body, (node_for(Book),), {"pii", "restricted"}) == 1
    assert body == {"owner": {"name": "A", "email": "new@example.com"}}


# --- plain dicts -------------------------------------------------------------------------------------


class RowKeys(BaseModel):
    email: str | None = pii_field(default=None)
    din: str | None = restricted_field(default=None)


class Snapshot(BaseModel):
    name: str
    rows: Annotated[list[dict[str, Any]], MaskedAs(RowKeys)] = []
    meta: dict[str, Any] = {}


def test_a_field_of_plain_dicts_is_masked_by_its_marker():
    assert tagged_paths((node_for(Snapshot),)) == ["rows.din:restricted", "rows.email:pii"]
    data = {"name": "MCA", "rows": [{"din": "01234567", "email": "a@x.in", "cin": "U1"}], "meta": {"email": "keep"}}
    assert mask(data, (node_for(Snapshot),), {"pii", "restricted"}) == 2
    assert data == {"name": "MCA", "rows": [{"din": None, "email": None, "cin": "U1"}], "meta": {"email": "keep"}}


def test_a_route_answering_plain_dicts_takes_its_keys_from_masked_as():
    app = FastAPI()

    @app.get("/rows")
    @masked_as(RowKeys)
    async def rows() -> list[dict]:
        return []

    @app.get("/raw")
    async def raw() -> list[dict]:
        return []

    @app.get("/own")
    @masked_in_route
    async def own() -> list[dict]:
        return []

    plans = {r.path: plan_for(r) for r in app.routes if isinstance(r, APIRoute)}
    assert tagged_paths(plans["/rows"].response) == ["din:restricted", "email:pii"]
    assert not plans["/raw"].any
    assert not plans["/own"].any and route_masks(own) == IN_ROUTE


def test_mask_with_and_strip_with_for_a_route_that_masks_itself():
    rows = [{"email": "a@x.in", "din": "01234567"}]
    assert mask_with(rows, RowKeys, (True, False)) == 1 and rows == [{"email": "a@x.in", "din": None}]
    body = {"email": None, "din": ""}
    assert strip_with(body, RowKeys, (False, False)) == 2 and body == {}


# --- the middleware, end to end --------------------------------------------------------------------

CLEARANCES = {"none": (False, False), "pii": (True, False), "all": (True, True)}


def _cleared(header: str = "x-clear"):
    async def dependency(request: Request) -> None:
        level = request.headers.get(header, "none")

        async def clearance():
            return CLEARANCES[level]

        await note_clearance(request, clearance)

    return dependency


Guarded = Annotated[None, Depends(_cleared())]
received: list[set[str]] = []


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/contact", response_model=Contact)
    async def get_contact(_: Guarded):
        return Contact(name="Asha", email="asha@example.com", din="01234567", phones=["98"])

    @app.get("/contacts", response_model=list[Contact])
    async def list_contacts(_: Guarded):
        return [Contact(name="Asha", email="asha@example.com"), Contact(name="Ravi", email="ravi@example.com")]

    @app.get("/open", response_model=Contact)
    async def open_contact():
        return Contact(name="Me", email="me@example.com")

    @app.get("/text", response_class=PlainTextResponse)
    async def text(_: Guarded) -> str:
        return "asha@example.com"

    @app.get("/missing", response_model=Contact)
    async def missing(_: Guarded):
        from fastapi import HTTPException  # noqa: PLC0415

        raise HTTPException(404, "no contact asha@example.com")

    @app.patch("/contact", response_model=Contact)
    async def patch_contact(body: Contact, _: Guarded):
        received.append(set(body.model_fields_set))
        return body

    @app.get("/plain")
    @masked_as(RowKeys)
    async def plain(_: Guarded) -> list[dict]:
        return [{"name": "Asha", "email": "asha@example.com", "din": "01234567", "due": "2028-06-30"}]

    @app.get("/twice", response_model=Contact, dependencies=[Depends(_cleared("x-clear-2"))])
    async def twice(_: Guarded):
        return Contact(name="Asha", email="asha@example.com", din="01234567")

    # The real app has a BaseHTTPMiddleware outside this one (main.py request_context).
    app.add_middleware(FieldMaskingMiddleware)

    @app.middleware("http")
    async def outer(request: Request, call_next):
        return await call_next(request)

    return app


@pytest.fixture
def client():
    received.clear()
    with TestClient(_app()) as c:
        yield c


def test_an_uncleared_caller_gets_the_fields_masked(client):
    r = client.get("/contact")
    assert r.status_code == 200
    assert r.json() == {"name": "Asha", "email": None, "din": None, "phones": []}
    assert int(r.headers["content-length"]) == len(r.content)


@pytest.mark.parametrize(("level", "email", "din"), [("pii", "asha@example.com", None),
                                                     ("all", "asha@example.com", "01234567")])
def test_clearance_shows_its_tier(client, level, email, din):
    body = client.get("/contact", headers={"x-clear": level}).json()
    assert (body["email"], body["din"]) == (email, din)


def test_a_list_answer_is_masked(client):
    assert [row["email"] for row in client.get("/contacts").json()] == [None, None]


def test_a_plain_dict_answer_is_masked_by_its_keys_and_keeps_its_shape(client):
    assert client.get("/plain").json() == [{"name": "Asha", "email": None, "din": None, "due": "2028-06-30"}]
    assert client.get("/plain", headers={"x-clear": "pii"}).json()[0]["email"] == "asha@example.com"


def test_a_route_without_a_permission_dependency_is_left_alone(client):
    assert client.get("/open").json()["email"] == "me@example.com"


def test_errors_and_non_json_answers_are_left_alone(client):
    assert client.get("/text").text == "asha@example.com"
    r = client.get("/missing")
    assert r.status_code == 404 and "asha@example.com" in r.text


def test_every_permission_on_a_route_must_clear_the_caller(client):
    body = client.get("/twice", headers={"x-clear": "all", "x-clear-2": "pii"}).json()
    assert (body["email"], body["din"]) == ("asha@example.com", None)


def test_a_masked_blank_sent_back_is_not_saved(client):
    # The form showed email and din masked and sends them back empty: they must not count as set.
    client.patch("/contact", json={"name": "Asha", "email": None, "din": "", "phones": []})
    assert received[-1] == {"name", "phones"}


def test_a_typed_value_is_saved_even_when_hidden(client):
    client.patch("/contact", json={"name": "Asha", "email": "new@example.com"})
    assert received[-1] == {"name", "email"}


def test_a_cleared_caller_can_clear_a_field(client):
    client.patch("/contact", json={"name": "Asha", "email": None}, headers={"x-clear": "all"})
    assert received[-1] == {"name", "email"}


# --- the real app ----------------------------------------------------------------------------------

# Routes that return or accept personal data with no permission dependency, and why that is right.
# Keyed by the endpoint's module; a new module here needs a reason.
UNGUARDED = {
    "app.api.v1.auth": "the caller's own account: sign-up, sign-in, codes, password, profile",
    "app.api.v1.consent": "a business owner answering an advisor's request through the link sent to them",
    "app.api.v1.me_reminders": "the caller's own mobile number",
    "app.api.v1.organisation": "the organisation's own team and advisors; changes are owner or partner only "
                               "(organisation._admin), and every member sees colleagues' work emails",
    "app.api.v1.platform_practices": "platform staff reviewing practices, not a company's data",
    "app.api.v1.portal": "a document link sent by email to the party it is for",
    "app.api.v1.practice_invites": "an invitee opening their own invitation",
}


def _closure(fn) -> dict:
    return {n: c.cell_contents for n, c in zip(fn.__code__.co_freevars, fn.__closure__ or ())}


def _guards(dependant, seen=None) -> list[tuple[str, ...]]:
    """The doctypes each permission dependency of a route checks."""
    seen = set() if seen is None else seen
    out: list[tuple[str, ...]] = []
    for sub in dependant.dependencies:
        call = sub.call
        if call is not None and id(call) not in seen:
            seen.add(id(call))
            name = getattr(call, "__qualname__", "")
            if name == "require_permission.<locals>._check":
                out.append((_closure(call)["doctype"],))
            elif name == "require_any_permission.<locals>._check":
                out.append(tuple(d for d, _a in _closure(call)["pairs"]))
        out += _guards(sub, seen)
    return out


def _routes():
    from app.main import app  # noqa: PLC0415

    def walk(routes):
        for r in routes:
            if isinstance(r, APIRoute):
                yield r, r
            elif hasattr(r, "effective_route_contexts"):
                for ctx in r.effective_route_contexts():
                    if isinstance(ctx.original_route, APIRoute):
                        yield ctx, ctx.original_route

    return [(ctx, route) for ctx, route in walk(app.routes) if plan_for(route).any]


def test_the_app_has_routes_with_personal_data():
    # A sanity check on the walk itself: if it found nothing the guards below would pass vacuously.
    assert len(_routes()) > 80


def test_every_route_with_personal_data_checks_a_permission():
    unguarded = sorted(
        f"{sorted(ctx.methods)} {ctx.path} ({route.endpoint.__module__})"
        for ctx, route in _routes()
        if not _guards(ctx.dependant) and route.endpoint.__module__ not in UNGUARDED
    )
    assert not unguarded, (
        "These routes return or accept personal data but no require_permission dependency sets "
        f"the caller's clearance, so nothing is masked: {unguarded}"
    )


def test_every_doctype_guarding_personal_data_is_marked_sensitive():
    # Otherwise no role can be given read_pii on it (the editor offers the switch only on
    # sensitive doctypes), and the data stays masked for everyone but the owner.
    unmarked = sorted({
        (doctype, ctx.path)
        for ctx, _route in _routes()
        for group in _guards(ctx.dependant)
        for doctype in group
        if not (CATALOGUE.get(doctype) and CATALOGUE[doctype].sensitive)
    })
    assert not unmarked


def test_the_allow_list_has_no_stale_entries():
    modules = {route.endpoint.__module__ for ctx, route in _routes() if not _guards(ctx.dependant)}
    assert set(UNGUARDED) <= modules, set(UNGUARDED) - modules


# Routes guarded by a doctype that holds personal data whose answer is a plain dict, a list, a
# file or nothing, with no ``masked_as`` / ``masked_in_route``, and why nothing in it needs hiding.
# Keyed "module:function" under app.api.v1. A new one needs a reason, or the keys it carries.
DOCUMENT = (
    "the document itself, issued or filed in full, for whoever may print or read what it is made "
    "from: masking a statutory or tax document would make it wrong"
)
PLAIN_ANSWERS = {
    "accounts.reports:dunning_print": DOCUMENT,
    "accounts.reports:statement_of_accounts_print": DOCUMENT,
    "accounts.sales_invoices:download_pdf": DOCUMENT,
    "compliance.e_documents:e_invoice": DOCUMENT + " (the IRP JSON)",
    "compliance.e_documents:e_way_bill": DOCUMENT + " (the e-way bill JSON)",
    "compliance.e_documents:push_e_invoice": "the IRP's reply: IRN, acknowledgement, status",
    "compliance.e_documents:push_e_way_bill": "the portal's reply: e-way bill number, validity, status",
    "practice:client_consent_certificate": DOCUMENT + " (the client's signed consent)",
    "secretarial.meetings:meeting_summary": DOCUMENT + " (the meeting's one-page summary for the file)",
    "secretarial.meetings:meeting_papers_zip": DOCUMENT + " (notice, agenda and papers as sent)",
    "secretarial.meetings:audit_export": DOCUMENT + " (evidence of where each notice was sent)",
    "accounts.workspace:workspace_stats": "counts and totals for the accounting home",
    "compliance.taxation_workspace:workspace_stats": "counts and totals for the taxation home",
    "compliance.taxation_workspace:get_taxation_enabled": "one switch",
    "compliance.taxation_workspace:put_taxation_enabled": "one switch",
    "core.companies:list_coa_templates": "names of chart-of-accounts templates",
    "core.print_settings:delete_address": "no answer",
    "drafts:delete_draft": "no answer",
    "practice:accept_request": "the new engagement's id",
    "practice:decline_request": "no answer",
    "practice:resign_client": "no answer",
    "reminder_settings:get_settings": "who gets which reminder, by role and team member name",
    "reminder_settings:put_settings": "who gets which reminder, by role and team member name",
    "reminder_settings:preview": "reminders due, by team member name; its 'email' is a delivery mode, not an address",
    "reminder_settings:sending_log": "System Settings, read only by administrators in the shipped roles; "
                                     "it names the colleague or client address a reminder went to",
    "reminder_settings:returns_filed": "which GST and TDS returns are due and marked filed",
    "reminder_settings:mark_filed": "the mark: form, period, date",
    "reminder_settings:unmark": "no answer",
    "secretarial.circulars:email_ctc": "echoes the addresses the caller just typed",
    "secretarial.client_requests:entity_files": "file names and categories",
    "secretarial.client_requests:list_templates": "the standard request lists",
    "secretarial.entities:demat_overview": "ISINs, the RTA and depositories, and holdings by member name and folio",
    "secretarial.entities:save_demat": "ISINs, the RTA and depositories, and holdings by member name and folio",
    "secretarial.library:browse": "standard resolution texts",
    "secretarial.mca:apply_company": "which fields were filled or skipped",
    "secretarial.mca:apply_directors": "counts, and company names not on the firm's list",
    "secretarial.meetings:compliance_panel": "notice, quorum and minute-book checks",
    "secretarial.persons:record_kyc_change": "which particulars changed (their names, not values) and the due date",
    "secretarial.persons:file_kyc_change": "which particulars changed (their names, not values) and the SRN",
    "secretarial.registers:list_registers": "register names",
    "tax.calendar:dispatch_reminders": "counts",
    "tax.computations:explain_run": "how each figure of a computation was reached",
}

# Untagged fields of typed answers that can hold plain dicts, on routes guarded by such a doctype,
# and why nothing in them needs hiding. Keyed "Model.field".
LOOSE_FIELDS = {
    "AgendaItemOut.dissents": "directors' names and what they dissented from",
    "AgendaItemOut.interests": "directors' names and the interest they declared",
    "AgendaItemOut.votes": "directors' names and votes",
    "CaptureResponse.attempts": "which reader ran, whether it worked, and its usage",
    "CaptureResponse.lines": "item rows read from a bill",
    "CheckOut.candidates": "parties that may match: name, id, GSTIN",
    "EntityResponse.registered_office": "the company's registered office, a public address on the MCA record",
    "Interest234PreviewOut.breakdown": "interest figures by month",
    "SystemSettingResponse.value": "company settings, read only by administrators in the shipped roles",
    "TaxComputationAdjustmentLineOut.explanation": "how an adjustment was worked out",
    "TaxComputationResultOut.breakdown": "the computation's figures",
    "TaxCreditEntryOut.source_refs": "the challans or certificates a credit comes from",
    "TaxFilingOut.canonical_snapshot": DOCUMENT + " (the return's values)",
    "TaxFilingOut.payload": DOCUMENT + " (the return as filed)",
    "TaxFilingOut.provider_response": "the e-filing reply: acknowledgement and status",
    "TaxLossSetoffEntryOut.explanation": "how a loss was set off",
    "TaxPolicyOverrideOut.params": "rates and thresholds of a tax rule",
    "TaxPreviewOut.breakdown": "the computation's figures",
    "TieOutOut.summary": "how the client's books tie out: totals and differences",
    "TransferOfferIssued.result": "what a transfer of clients would move: counts",
    "TransferOfferResponse.result": "what a transfer of clients would move: counts",
}


def _holds_plain_dicts(annotation) -> bool:
    if annotation in (typing.Any, object, dict):
        return True
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return False
    if typing.get_origin(annotation) is dict:
        args = typing.get_args(annotation)
        return not args or _holds_plain_dicts(args[1])
    return any(_holds_plain_dicts(arg) for arg in typing.get_args(annotation))


def _loose_fields(model, seen: set, out: set) -> None:
    if model in seen:
        return
    seen.add(model)
    for name, info in model.model_fields.items():
        if declared_sensitivity(info) in ("pii", "restricted") or any(isinstance(m, MaskedAs) for m in info.metadata):
            continue
        if _holds_plain_dicts(info.annotation):
            out.add(f"{model.__name__}.{name}")
        for sub in _models_in(info.annotation) + _map_values(info.annotation):
            _loose_fields(sub, seen, out)


def _plain_spots():
    """(answers, fields): routes guarded by a sensitive doctype that answer plain data with no
    keys named, and untagged plain-dict fields in the typed answers of such routes."""
    from app.main import app  # noqa: PLC0415

    answers: dict[str, str] = {}
    fields: dict[str, set[str]] = {}

    def walk(routes):
        for r in routes:
            if isinstance(r, APIRoute):
                yield r, r
            elif hasattr(r, "effective_route_contexts"):
                for ctx in r.effective_route_contexts():
                    if isinstance(ctx.original_route, APIRoute):
                        yield ctx, ctx.original_route

    for ctx, route in walk(app.routes):
        if not any(CATALOGUE.get(d) and CATALOGUE[d].sensitive for group in _guards(ctx.dependant) for d in group):
            continue
        hint = route_masks(route.endpoint)
        if hint == IN_ROUTE or (isinstance(hint, tuple) and hint[0] is not None):
            continue
        key = f"{route.endpoint.__module__.removeprefix('app.api.v1.')}:{route.endpoint.__name__}"
        models = _models_in(route.response_model)
        if not models:
            answers[key] = f"{sorted(ctx.methods)} {ctx.path}"
            continue
        out: set[str] = set()
        for model in models:
            _loose_fields(model, set(), out)
        for name in out:
            fields.setdefault(name, set()).add(key)
    return answers, fields


def test_every_plain_answer_guarded_by_personal_data_names_its_keys():
    answers, fields = _plain_spots()
    unnamed = sorted(f"{key} {where}" for key, where in answers.items() if key not in PLAIN_ANSWERS)
    assert not unnamed, (
        "These routes are guarded by a doctype holding personal data but answer plain data, which "
        "masking cannot see. Name the personal keys with @masked_as(Keys), mask in the route "
        f"(@masked_in_route), or list the route in PLAIN_ANSWERS with the reason it carries none: {unnamed}"
    )
    loose = sorted(f"{name} (on {sorted(keys)[0]})" for name, keys in fields.items() if name not in LOOSE_FIELDS)
    assert not loose, (
        "These fields hold plain dicts in answers guarded by a doctype holding personal data. "
        "Mark them Annotated[..., MaskedAs(Keys)] or list them in LOOSE_FIELDS with the reason: "
        f"{loose}"
    )


def test_the_plain_data_lists_have_no_stale_entries():
    answers, fields = _plain_spots()
    assert set(PLAIN_ANSWERS) <= set(answers), set(PLAIN_ANSWERS) - set(answers)
    assert set(LOOSE_FIELDS) <= set(fields), set(LOOSE_FIELDS) - set(fields)


def test_the_routes_that_carry_personal_plain_data_are_covered():
    # The ones found leaking in the live check on 29 December 2026: each must stay covered.
    from app.api.v1.secretarial import circulars, client_requests, persons, registers  # noqa: PLC0415

    for endpoint in (persons.kyc_tracker, client_requests.get_request, client_requests.list_requests,
                     client_requests.reminder_history, circulars.prefill):
        assert isinstance(route_masks(endpoint), tuple), endpoint.__name__
    for endpoint in (registers.list_rows, registers.export_rows, registers.create_row, registers.update_row):
        assert route_masks(endpoint) == IN_ROUTE, endpoint.__name__
