"""The reminder catalogue (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §5, §6.2).

One entry per reminder or alert type: its key, category, labels, who may receive it ("needs"),
the defaults per role, and what a person can change. The API sends labels from here, so a new type
shows in the app without an app update. Adding a type means one entry here and a finder in
``finders.py`` (or an ``alerts.emit`` call where the event happens).

Defaults are written against the built-in role names. Owners can customise roles, so who *may*
receive a type is decided by permissions (``needs``); the role defaults only decide whether it starts
on. A role with permission but no default here starts **off** (available, switched off).
"""

from __future__ import annotations

from dataclasses import dataclass, field

OWNER = "System Manager"  # held in a company by its owners (a practice's partners)

CATEGORIES: dict[str, str] = {
    "money_in": "Money coming in",
    "money_out": "Money going out",
    "bank": "Bank",
    "tax": "GST, TDS and income tax",
    "company_law": "Company law",
    "requests": "CA / CS requests and access",
    "work": "Approvals, drafts and tasks",
    "stock": "Stock and production",
    "account": "Team and access",
}

EMAIL_MODES = ("instant", "digest", "off")
SCOPES = ("mine", "all")

# Special "needs" markers, beside (doctype, action) pairs.
NEEDS_OWNER = "owner"  # holds System Manager in the company
NEEDS_TARGET = "target"  # only the people the event names (an assignee, the person whose role changed)


@dataclass(frozen=True)
class ReminderType:
    key: str
    category: str
    label: str
    description: str
    kind: str  # reminder (time-based, from the daily run) | alert (an event)
    needs: tuple = ()  # (doctype, action) pairs, any one is enough; or NEEDS_OWNER / NEEDS_TARGET
    defaults: dict[str, str] = field(default_factory=dict)  # role -> on | mine | off
    scope: bool = False  # "only mine / everything I can see" offered
    before_options: tuple[int, ...] = ()  # days before the due date; 0 = on the day
    before_default: tuple[int, ...] = ()
    after_options: tuple[int, ...] = ()  # first reminder after N days
    after_default: tuple[int, ...] = ()
    repeat_options: tuple[int, ...] = ()  # repeat every N days after the first (0 = never)
    repeat_default: int = 0
    max_sends: int = 8  # after-due stages at most (the first plus repeats)
    email_default: str = "digest"
    priority: str = "normal"  # high: someone is waiting on you
    locked: bool = False  # cannot be switched off (team and access types)
    group_noun: str = "items"  # "8 invoices overdue": the bundle's noun
    actions: tuple[str, ...] = ("open", "snooze", "mute")
    phase: int = 1

    @property
    def has_timing(self) -> bool:
        return bool(self.before_options or self.after_options)


_ACC = ("Accounts Manager", "Accounts User")

# Projected / delegated roles a firm's people hold inside a client's company (§6.2, practice table):
# at Prepare or Full they hear about the client's own deadlines; at View they do not by default.
_FIRM_PREPARE = {"Practice Preparer": "on", "Practice Accountant": "on", "Delegated CA Preparer": "on"}


TYPES: tuple[ReminderType, ...] = (
    # --- Money coming in ---------------------------------------------------------------------
    ReminderType(
        "receivable.invoice_overdue", "money_in", "Customer invoice overdue",
        "When a customer has not paid an invoice by its due date.", "reminder",
        needs=(("Sales Invoice", "read"),),
        defaults={OWNER: "on", "Accounts Manager": "on", "Accounts User": "on", "Sales Manager": "on",
                  "Sales User": "mine", "Viewer": "off", "Practice Accountant": "off"},
        scope=True, after_options=(1, 3, 7), after_default=(1,), repeat_options=(0, 3, 7, 15), repeat_default=7,
        group_noun="invoices",
    ),
    # --- Money going out ---------------------------------------------------------------------
    ReminderType(
        "payable.bill_due_soon", "money_out", "Supplier bill due soon",
        "A few days before a supplier bill falls due.", "reminder",
        needs=(("Purchase Invoice", "read"),),
        defaults={OWNER: "on", "Accounts Manager": "on", "Accounts User": "on", "Purchase Manager": "off",
                  "Purchase User": "off", "Viewer": "off"},
        scope=True, before_options=(7, 3, 1, 0), before_default=(3,), group_noun="bills",
    ),
    ReminderType(
        "payable.bill_overdue", "money_out", "Supplier bill overdue",
        "When a supplier bill is past its due date and not fully paid.", "reminder",
        needs=(("Purchase Invoice", "read"),),
        defaults={OWNER: "on", "Accounts Manager": "on", "Accounts User": "on", "Purchase Manager": "on",
                  "Purchase User": "mine", "Viewer": "off"},
        scope=True, after_options=(1, 3, 7), after_default=(1,), repeat_options=(0, 3, 7, 15), repeat_default=7,
        group_noun="bills",
    ),
    # --- GST, TDS and income tax -------------------------------------------------------------
    ReminderType(
        "gst.return_due", "tax", "GST return due",
        "GSTR-1 and GSTR-3B before their due dates (monthly filers). Stops when the return is marked filed.",
        "reminder",
        needs=(("GST Return", "read"), ("GST Return", "report")),
        defaults={OWNER: "on", "Accounts Manager": "on", "Accounts User": "off", "Sales Manager": "off",
                  "Purchase Manager": "off", "Viewer": "off", "Delegated GST Returns": "on", **_FIRM_PREPARE},
        before_options=(7, 3, 1, 0), before_default=(7, 3, 1, 0), group_noun="returns",
        actions=("open", "mark_filed", "snooze", "mute"),
    ),
    ReminderType(
        "gst.return_late", "tax", "GST return late",
        "A GST return whose due date has passed and that is not marked filed. The late fee grows each day.",
        "reminder",
        needs=(("GST Return", "read"), ("GST Return", "report")),
        defaults={OWNER: "on", "Accounts Manager": "on", "Accounts User": "off", "Sales Manager": "off",
                  "Purchase Manager": "off", "Viewer": "off", "Delegated GST Returns": "on", **_FIRM_PREPARE},
        after_options=(1, 3, 7), after_default=(1,), repeat_options=(0, 3, 7), repeat_default=3, max_sends=4,
        group_noun="returns", actions=("open", "mark_filed", "snooze", "mute"),
    ),
    ReminderType(
        "tds.deposit_due", "tax", "TDS to deposit",
        "TDS deducted in a month and not yet deposited, before the challan due date.", "reminder",
        needs=(("TDS Return", "read"), ("TDS Return", "report"), ("GL Entry", "report")),
        defaults={OWNER: "on", "Accounts Manager": "on", "Accounts User": "off", "Viewer": "off",
                  "Delegated TDS Returns": "on", **_FIRM_PREPARE},
        before_options=(7, 3, 1, 0), before_default=(3, 1), group_noun="months",
    ),
    ReminderType(
        "tds.return_due", "tax", "TDS return due",
        "The quarterly TDS return (24Q / 26Q) before its due date, and after it until marked filed.",
        "reminder",
        needs=(("TDS Return", "read"), ("TDS Return", "report")),
        defaults={OWNER: "on", "Accounts Manager": "on", "Accounts User": "off", "Viewer": "off",
                  "Delegated TDS Returns": "on", **_FIRM_PREPARE},
        before_options=(7, 3, 1, 0), before_default=(7, 3, 1), after_options=(1, 3, 7), after_default=(1,),
        repeat_options=(0, 7), repeat_default=7, max_sends=4, group_noun="returns",
        actions=("open", "mark_filed", "snooze", "mute"),
    ),
    ReminderType(
        "incometax.advance_tax_due", "tax", "Advance tax instalment due",
        "Before an advance-tax instalment date, when there is a shortfall.", "reminder",
        needs=(("Income Tax Computation", "read"),),
        defaults={OWNER: "on", "Accounts Manager": "on", "Accounts User": "off", "Viewer": "off",
                  "Delegated Income Tax": "on", **_FIRM_PREPARE},
        before_options=(7, 3, 1, 0), before_default=(7, 1), group_noun="instalments",
    ),
    # --- Company law -------------------------------------------------------------------------
    ReminderType(
        "cosec.filing_due", "company_law", "ROC filing due",
        "A secretarial filing (AOC-4, MGT-7, DIR-3 KYC...) before its due date. Stops when filed or waived.",
        "reminder",
        needs=(("Secretarial Compliance Item", "read"),),
        defaults={OWNER: "on", "Accounts Manager": "off", "Company Secretary": "on", "CS Associate": "mine",
                  "Compliance Reviewer": "off", "CS Trainee": "off", "Practice Manager": "on",
                  "Practice Staff": "mine", "Practice Article": "off", "Delegated CS Secretarial": "on",
                  **_FIRM_PREPARE},
        scope=True, before_options=(30, 15, 7, 3, 1, 0), before_default=(30, 7, 1, 0), group_noun="filings",
    ),
    ReminderType(
        "cosec.filing_overdue", "company_law", "ROC filing overdue",
        "A secretarial filing past its due date. Additional fees run each day.", "reminder",
        needs=(("Secretarial Compliance Item", "read"),),
        defaults={OWNER: "on", "Accounts Manager": "off", "Company Secretary": "on", "CS Associate": "mine",
                  "Compliance Reviewer": "off", "CS Trainee": "off", "Practice Manager": "on",
                  "Practice Staff": "mine", "Practice Article": "off", "Delegated CS Secretarial": "on",
                  **_FIRM_PREPARE},
        scope=True, after_options=(1, 3, 7), after_default=(1,), repeat_options=(0, 3, 7, 15), repeat_default=7,
        group_noun="filings",
    ),
    ReminderType(
        "cosec.task_due", "company_law", "My task due",
        "A secretarial task assigned to you, the day before, on the day and while it is late.", "reminder",
        needs=(NEEDS_TARGET,),
        defaults={OWNER: "on", "Company Secretary": "on", "CS Associate": "on", "Compliance Reviewer": "on",
                  "CS Trainee": "on", "Practice Manager": "on", "Practice Staff": "on", "Practice Article": "on"},
        before_options=(3, 1, 0), before_default=(1, 0), after_options=(1, 3), after_default=(1,),
        repeat_options=(0, 3, 7), repeat_default=3, group_noun="tasks",
    ),
    ReminderType(
        "cosec.approval_waiting", "company_law", "Approval waiting for me",
        "Someone asked for a second signature that you can give.", "alert",
        needs=(("Secretarial Approval", "submit"),),
        defaults={OWNER: "on", "Accounts Manager": "on", "Company Secretary": "on", "Compliance Reviewer": "on",
                  "Practice Manager": "on"},
        email_default="instant", priority="high", group_noun="approvals",
    ),
    ReminderType(
        "cosec.approval_decided", "company_law", "My approval request decided",
        "A checker approved or rejected something you asked for.", "alert",
        needs=(NEEDS_TARGET,), defaults={"*": "on"}, email_default="instant", actions=("open",),
    ),
    # --- CA / CS requests and access ---------------------------------------------------------
    ReminderType(
        "requests.client_responded", "requests", "Client sent documents",
        "A client answered items on a request list (one alert per list a day).", "alert",
        needs=(("Secretarial Entity", "read"),),
        defaults={OWNER: "off", "Company Secretary": "on", "CS Associate": "mine", "Practice Manager": "on",
                  "Practice Staff": "mine", "Practice Article": "mine"},
        scope=True, group_noun="lists", actions=("open",),
    ),
    ReminderType(
        "requests.client_silent", "requests", "Client not answering",
        "A client has not answered a request list after several reminders.", "reminder",
        needs=(("Secretarial Entity", "read"),),
        defaults={OWNER: "on", "Company Secretary": "on", "CS Associate": "mine", "Practice Manager": "on",
                  "Practice Staff": "mine", "Practice Article": "mine"},
        scope=True, group_noun="lists", actions=("open", "remind_now", "snooze", "mute"),
    ),
    ReminderType(
        "access.consent_waiting", "requests", "Practice asks to see my books",
        "A CA or CS practice asked for access to your company's records. Approve or decline.", "alert",
        needs=(NEEDS_OWNER,), defaults={OWNER: "on"}, locked=True, email_default="instant", priority="high",
        actions=("open",),
    ),
    ReminderType(
        "access.ending_soon", "requests", "Advisor access ending",
        "A practice's access to a business's records ends soon.", "reminder",
        needs=(NEEDS_OWNER,), defaults={OWNER: "on"}, before_options=(30, 7, 1), before_default=(30, 7),
        actions=("open",),
    ),
    ReminderType(
        "access.changed", "requests", "Practice changed who works on my books",
        "Your practice added or removed people working in your company's records.", "alert",
        needs=(NEEDS_OWNER,), defaults={OWNER: "on"}, locked=True, actions=("open",),
    ),
    ReminderType(
        "practice.client_request_received", "requests", "Business wants us as their advisor",
        "A business asked your practice to act for it.", "alert",
        needs=(NEEDS_OWNER,), defaults={OWNER: "on"}, locked=True, email_default="instant", priority="high",
        actions=("open",),
    ),
    ReminderType(
        "practice.assigned", "requests", "I was added to a client",
        "A partner or manager put you on a client's team.", "alert",
        needs=(NEEDS_TARGET,), defaults={"*": "on"}, actions=("open",),
    ),
    # --- Approvals, drafts and tasks ---------------------------------------------------------
    ReminderType(
        "work.drafts_waiting", "work", "Drafts waiting for me to submit",
        "Once a day, when drafts you can submit have waited at least a day.", "reminder",
        needs=(NEEDS_TARGET,),
        defaults={OWNER: "off", "Accounts Manager": "on", "Accounts User": "on", "Sales Manager": "on",
                  "Sales User": "on", "Purchase Manager": "on", "Purchase User": "on", "Stock Manager": "on",
                  "Stock User": "on", "Manufacturing Manager": "on", "Manufacturing User": "on",
                  "Company Secretary": "on", "CS Associate": "on"},
        actions=("open", "snooze"),
    ),
    # --- Team and access ---------------------------------------------------------------------
    ReminderType(
        "team.invite_accepted", "account", "Team member joined",
        "Someone you invited accepted and joined the company.", "alert",
        needs=(NEEDS_OWNER,), defaults={OWNER: "on"}, locked=True, actions=("open",),
    ),
    ReminderType(
        "team.role_changed", "account", "My role changed",
        "An owner changed what you can do in a company.", "alert",
        needs=(NEEDS_TARGET,), defaults={"*": "on"}, locked=True, actions=("open",),
    ),
    ReminderType(
        "account.reminders_nobody", "account", "Reminders that reached nobody",
        "Weekly: reminder types that nobody in the company receives, so a gap does not stay silent.",
        "reminder",
        needs=(NEEDS_OWNER,), defaults={OWNER: "on"}, locked=True, actions=("open",),
    ),
)

BY_KEY: dict[str, ReminderType] = {t.key: t for t in TYPES}


def get(key: str) -> ReminderType | None:
    return BY_KEY.get(key)


def default_for(rtype: ReminderType, roles: set[str]) -> str | None:
    """The strongest default among the person's roles: on > mine > off; None when no role names it."""
    rank = {"on": 3, "mine": 2, "off": 1}
    best: str | None = rtype.defaults.get("*")
    for role in roles:
        value = rtype.defaults.get(role)
        if value and (best is None or rank[value] > rank[best]):
            best = value
    return best
