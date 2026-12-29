# Demo accounts: every login, password and mobile number

> **For:** anyone who demonstrates or tests OptiERP on a development database: the team, demo
> presenters, and the mobile app developer. **Status:** 2026-12-28, checked against the local `erp`
> database. **Kept true by** `backend/tests/unit/test_demo_accounts.py`, which fails when a demo
> login or its number in `backend/scripts/seed_demo_accounts.py` is missing here.

Everything here is **demo data on development databases**. Production and staging refuse these
passwords and refuse to run the demo seeds (`app/core/production_guard.py`). Never reuse them.

## 1. Before you start

- **Which database.** These are the logins on the local `erp` database, the one `.\dev.cmd start`
  uses. The Docker stack's backend has its own, older database with other accounts. If a listed login
  is refused, first make sure you are on the local backend (`127.0.0.1:8000`).
- **Two demo passwords.** `Demo!Pass123` for Mango Appliances Demo and the secretarial demo;
  `Demo@12345` for the advisor, practice-levels and showcase demos. Each table says which.
- **Sign in by mobile number.** Every demo login below has a made-up mobile number, already
  confirmed. On the login page choose **Sign in with mobile number instead**, type the number
  (`90000 20002` works; so does `+91 90000 20002`) → **Send code**. In development no message is
  sent: the code shows on screen in an amber box. Type it in → you are signed in.
- **Limits.** 10 sign-ins a minute from one machine; 5 wrong passwords lock that email for 15 minutes;
  one code a minute per number.

## 2. One login per role (Mango Appliances Demo)

Each login holds **that one role and nothing else** in Mango Appliances Demo, so you can show what
the role alone can and cannot do. Password for all: **`Demo!Pass123`**. Made by
`python -m scripts.seed_demo_accounts`.

| Role | Email | Password | Mobile | What the role does |
|---|---|---|---|---|
| System Manager | `system.manager@demo-erp.com` | `Demo!Pass123` | +91 90000 20001 | The owner: everything in every module, plus people, roles, settings and advisors |
| Accounts Manager | `accounts.manager@demo-erp.com` | `Demo!Pass123` | +91 90000 20002 | Runs the books: journals, payments, invoices, budgets, banks, assets and tax computations, including cancelling and deleting drafts; sees contact, PAN and bank details |
| Accounts User | `accounts.user@demo-erp.com` | `Demo!Pass123` | +91 90000 20003 | Accounts clerk: enters and submits journals, payments and invoices; cannot cancel or delete; personal details hidden |
| Stock Manager | `stock.manager@demo-erp.com` | `Demo!Pass123` | +91 90000 20004 | Runs the store: receipts, deliveries, stock entries and counts, including cancelling and deleting drafts; items and price lists |
| Stock User | `stock.user@demo-erp.com` | `Demo!Pass123` | +91 90000 20005 | Store keeper: records receipts, deliveries, stock entries and counts; cannot cancel or delete |
| Purchase Manager | `purchase.manager@demo-erp.com` | `Demo!Pass123` | +91 90000 20006 | Runs buying: material requests, RFQs, purchase orders, receipts and supplier invoices, including cancelling and deleting drafts; suppliers, contact details hidden |
| Purchase User | `purchase.user@demo-erp.com` | `Demo!Pass123` | +91 90000 20007 | Buyer: raises requests, RFQs, orders and receipts, drafts supplier invoices; cannot cancel or delete |
| Sales Manager | `sales.manager@demo-erp.com` | `Demo!Pass123` | +91 90000 20008 | Runs sales: quotations, orders, deliveries and invoices, including cancelling and deleting drafts; customers with contact details, and pricing |
| Sales User | `sales.user@demo-erp.com` | `Demo!Pass123` | +91 90000 20009 | Salesperson: raises quotations, orders and deliveries, drafts invoices; cannot cancel or delete; customers' contact details hidden |
| Manufacturing Manager | `manufacturing.manager@demo-erp.com` | `Demo!Pass123` | +91 90000 20010 | Runs production: BOMs, plans, work orders, job cards and inspections, including cancelling; routings |
| Manufacturing User | `manufacturing.user@demo-erp.com` | `Demo!Pass123` | +91 90000 20011 | Shop floor: enters and submits work orders, job cards, stock entries and inspections; cannot cancel |
| Company Secretary | `company.secretary@demo-erp.com` | `Demo!Pass123` | +91 90000 20012 | Runs statutory records, registers, meetings and compliance, including cancelling and deleting; sees personal and KYC details |
| CS Associate | `cs.associate@demo-erp.com` | `Demo!Pass123` | +91 90000 20013 | Prepares secretarial records and registers; cannot submit, cancel, waive or issue certified copies; personal and KYC details hidden |
| CS Trainee | `cs.trainee@demo-erp.com` | `Demo!Pass123` | +91 90000 20014 | Reads secretarial records and registers, personal and KYC details hidden; changes nothing |
| Compliance Reviewer | `compliance.reviewer@demo-erp.com` | `Demo!Pass123` | +91 90000 20015 | Approves compliance items and publishes statutory content; reads the other secretarial records |
| Viewer | `viewer@demo-erp.com` | `Demo!Pass123` | +91 90000 20016 | Reads, prints and reports on every business record; changes nothing |

What a role does comes from its description in `backend/data/seeds/roles.json`. If someone changed a
role for Mango under **Setup → Roles**, these logins show the changed role.
`python -m scripts.seed_access_demo` puts Mango's roles back to their defaults.

## 3. Practice roles (Verma & Co Demo)

The three roles a CA / CS practice gives its own people. Each login holds one of them in the
practice, with clients assigned so there is something to see. Password: **`Demo@12345`**. Made by
`python -m scripts.seed_practice_levels_demo`.

| Role | Email | Password | Mobile | What you see |
|---|---|---|---|---|
| Practice Manager | `manager@verma.example.com` | `Demo@12345` | +91 90000 50002 | Every client of the practice; decides who works on which; on no client team |
| Practice Staff | `staff@verma.example.com` | `Demo@12345` | +91 90000 50003 | Only assigned clients: Lotus Garments at View, Rose Bakery at Full |
| Practice Article | `article@verma.example.com` | `Demo@12345` | +91 90000 50004 | Only assigned clients, at View or Prepare: Lotus and Rose at Prepare |

The practice's owner (System Manager of the practice) is `partner@verma.example.com`, in section 4.

## 4. Every other demo login, by demo guide

### Mango Appliances Demo: business demo and access management

Made by `python -m scripts.seed_demo` and `python -m scripts.seed_access_demo`. Used in the
payments, invoice tracker, taxation and access management guides.

| Who | Email | Password | Mobile | Roles in Mango Appliances Demo |
|---|---|---|---|---|
| Maya | `manager@demo-erp.com` | `Demo!Pass123` | +91 90000 10001 | Accounts, Stock, Purchase and Sales Manager (present as Maya) |
| Arun | `books@demo-erp.com` | `Demo!Pass123` | +91 90000 10002 | Accounts User (bookkeeper) |
| Sara | `sales@demo-erp.com` | `Demo!Pass123` | +91 90000 10003 | Sales User and Stock User; no payments or banking |
| Suresh | `store@demo-erp.com` | `Demo!Pass123` | +91 90000 10004 | Stock User |
| Priya | `production@demo-erp.com` | `Demo!Pass123` | +91 90000 10005 | Manufacturing Manager |
| Meera | `owner@demo-erp.com` | `Demo!Pass123` | +91 90000 10006 | System Manager (owner) |
| Ravi | `floor@demo-erp.com` | `Demo!Pass123` | +91 90000 10007 | Manufacturing User |
| Neha | `auditor@demo-erp.com` | `Demo!Pass123` | +91 90000 10008 | Viewer |
| Karan | `rep@demo-erp.com` | `Demo!Pass123` | +91 90000 10009 | Sales User, **own sales documents only** |

### Secretarial demo

Made by `python -m scripts.seed_secretarial_demo` and `python -m scripts.seed_secretarial_practice`.
Used in SECRETARIAL_FULL_DEMO_GUIDE.md and SECRETARIAL_CS_EVALUATION_GUIDE.md.

| Who | Email | Password | Mobile | Organisation and roles |
|---|---|---|---|---|
| Rahul | `cs@optireachsecretarial.com` | `Demo!Pass123` | +91 90000 30001 | Runs the CS firm. OptiReach Demo Pvt Ltd: Company Secretary, Sales User; Mango: Delegated CS Secretarial |
| Meera | `partner@optireachsecretarial.com` | `Demo!Pass123` | +91 90000 30002 | Second CS and checker. OptiReach Demo Pvt Ltd: Company Secretary |
| Neha | `associate@optireachsecretarial.com` | `Demo!Pass123` | +91 90000 30003 | Associate and maker; cannot approve. OptiReach Demo Pvt Ltd: CS Associate |
| Priya | `owner@mangoappliances.com` | `Demo!Pass123` | +91 90000 30004 | Owner of Mango. Mango Appliances Demo: Company Secretary, Accounts Manager |
| Vikram | `owner@riverdalefoods.in` | `Demo!Pass123` | +91 90000 30005 | Owner of Riverdale; receives the hand-over. Company Secretary, Accounts Manager |
| Kavita | `owner@kestrelcomponents.in` | `Demo!Pass123` | +91 90000 30006 | Owner of Kestrel Components. Company Secretary, Accounts Manager |
| Sunita | `owner@sunrisetextiles.in` | `Demo!Pass123` | +91 90000 30007 | Owner of Sunrise Textiles. Company Secretary, Accounts Manager |

### Advisor consent and appointment

Made by `python -m scripts.seed_advisor_demo`, except the last two, which ADVISOR_CONSENT_DEMO_GUIDE.md
creates during its scenarios (type the mobile number shown here on the sign-up form).

| Who | Email | Password | Mobile | Organisation and roles |
|---|---|---|---|---|
| Rohan Mehta | `partner@mehta.example.com` | `Demo@12345` | +91 90000 40001 | Mehta & Co (CA practice), partner; listed and verified |
| Arjun Kulkarni | `article@mehta.example.com` | `Demo@12345` | +91 90000 40002 | Mehta & Co, Practice Staff |
| Kiran Shah | `partner@shah.example.com` | `Demo@12345` | +91 90000 40003 | Shah Partners (CA and CS practice), partner; not yet verified |
| Lakshmi Iyer | `partner@iyer.example.com` | `Demo@12345` | +91 90000 40004 | Iyer Associates (CS practice), partner; cannot be listed |
| Anita Desai | `owner@bharatretail.example.com` | `Demo@12345` | +91 90000 40005 | Bharat Retail Pvt Ltd, owner |
| Priya Nair | `accounts@bharatretail.example.com` | `Demo@12345` | +91 90000 40006 | Bharat Retail, accountant (Accounts, Sales, Purchase, Stock Manager); cannot consent |
| Vikram Rao | `owner@coastalstores.example.com` | `Demo@12345` | +91 90000 40007 | Coastal Stores LLP, owner |
| Meera Joshi | `owner@deccanfoods.example.com` | `Demo@12345` | +91 90000 40008 | Deccan Foods Pvt Ltd, owner |
| Kapoor | `ca@kapoor.example.com` | `Demo@12345` | +91 90000 40009 | Kapoor & Associates (CA practice), partner; made in scenario E |
| (you) | `founder@newshop.example.com` | `Demo@12345` | +91 90000 40010 | New Shop Pvt Ltd, owner; made in scenario G (not on `erp` yet) |

Scenario S's `asha@bharatretail.example.com` joins by email invitation, which asks for no mobile
number; she has none.

### Practice levels (Verma & Co Demo)

Made by `python -m scripts.seed_practice_levels_demo`. Used in ACCESS_MANAGEMENT_DEMO_GUIDE.md.

| Who | Email | Password | Mobile | Organisation and roles |
|---|---|---|---|---|
| Vikram Verma | `partner@verma.example.com` | `Demo@12345` | +91 90000 50001 | Verma & Co Demo, partner (System Manager); every client at Full |
| Kavya | `manager@verma.example.com` | `Demo@12345` | +91 90000 50002 | Practice Manager (section 3) |
| Rahul | `staff@verma.example.com` | `Demo@12345` | +91 90000 50003 | Practice Staff (section 3) |
| Anil | `article@verma.example.com` | `Demo@12345` | +91 90000 50004 | Practice Article (section 3) |
| Rosa | `owner@rosebakery.example.com` | `Demo@12345` | +91 90000 50005 | Rose Bakery Demo, owner of the connected business |

### Showcase

| Who | Email | Password | Mobile | Organisation and roles |
|---|---|---|---|---|
| Demo user | `demo@optireach.in` | `Demo@12345` | +91 90000 60001 | OptiReach Demo tenant; made by `python -m scripts.seed_showcase` (not run on `erp`, so not there now) |

## 5. Delegated and projected roles

Nobody gives these by hand. A practice member gets them in a client's books when the business gives
the practice access (delegated) or when a partner assigns the member to a managed client
(projected). To show one, follow ADVISOR_CONSENT_DEMO_GUIDE.md or ACCESS_MANAGEMENT_DEMO_GUIDE.md.

| Role | Given when | Who holds it on `erp` now |
|---|---|---|
| Delegated CA Bookkeeping, Delegated CS Facts, Delegated CS Reports, Delegated CS Ledger, Delegated CS Banking | A business grants a practice bookkeeping access | Kapoor in Deccan Foods; Vikram Verma and Rahul (staff) in Rose Bakery; Anil (article) has all but Bookkeeping there |
| Delegated CA Preparer | As above, for a member at Prepare | Anil (article) in Rose Bakery |
| Delegated CS Secretarial | A business grants a CS practice secretarial access | Rahul (cs@optireachsecretarial) in Mango |
| Delegated CS Observer | A read-only secretarial engagement | Nobody yet |
| Delegated GST Returns, Delegated TDS Returns, Delegated Income Tax | A business grants a practice GST, TDS or income-tax work | Nobody yet: grant Mehta & Co (it offers all three) GST, TDS or income tax in the advisor guide |
| Practice Viewer | A partner assigns a member to a managed client at View | Rahul (staff) in Lotus Garments |
| Practice Preparer | As above, at Prepare | Anil (article) in Lotus Garments |
| Practice Accountant | As above, with full accounting work | None of the demo logins |

## 6. The platform admin

`admin@example.com` is the platform admin and System Manager of Mango, OptiReach Demo, the three
client accounts, Optireach Tech and Mehta & Associates (POC). Its password is chosen when a database
is first seeded (`python -m scripts.seed --admin-password ...`). The scripts' default and some older
guides say `ChangeMe!123`, but on this machine's `erp` it was changed, and it is not recorded here:
ask whoever set it. Do not guess: five wrong tries lock the email for 15 minutes.

It has **no mobile number on purpose**. While codes are simulated, anyone who knows a number can
sign in with it, which would get round the admin's own password.

## 7. Other accounts on `erp`

These are on the database but are not demo logins. Do not use them in a demo.

- `nitesh@example.com` (Nitesh CA, a practice owner, `Demo@12345`): made by hand; no seed makes it.
- `owner@saptarang-office.example.in` (Saptarang Office Supplies, the Tally migration test company)
  and `partner@mehta-poc.in` (the November practice trial): passwords not recorded.
- Leftovers of automated test runs, with throw-away passwords: `owner<number>@gupta.in`,
  `acct<number>@gupta.in`, `partner<number>@kapoor.in`, `article<number>@kapoor.in`,
  `cs<number>@iyer.in`, and similar addresses at `sharma.in`, `nairfresh.in`, `rao.in`, `verma.in`
  and `importcheck.in`; `signup-<kind>-<number>@demo-erp.com`; two disabled clerks.
- `system@optireach.internal`: the scheduled-jobs actor. Disabled; nobody can sign in as it.
- Personal accounts of real people. They are left out of this page on purpose.

## 8. How the mobile numbers work

- **Made up, in blocks.** Every demo number is `+91 90000` plus five digits; the first digit says
  which seed made the login: 1 Mango demo, 2 one login per role, 3 secretarial, 4 advisor consent,
  5 practice levels, 6 showcase.
- **Confirmed in simulation only.** `python -m scripts.seed_demo_accounts` marks each number as
  confirmed by `simulated`. A number confirmed that way stops counting the moment real codes are
  switched on (`OTP_DELIVERY`, `app/services/otp.py`), so no SMS or WhatsApp ever goes to these
  numbers, and they cannot sign anyone in on a server that sends real codes.
- **New sign-ups.** The sign-up form now asks for a mobile number. It is saved **unconfirmed**: to
  sign in with it, the person confirms it once with a code under **My reminders → My mobile
  number**.
- **Changing one.** Change the number in `backend/scripts/seed_demo_accounts.py` and in this page
  (the unit test checks they match), then run the script again.

## 9. Recreating or resetting the logins

From `backend/`, in this order. Each guide's setup section has its own options. A script that
signs in as the admin takes the admin's password.

```text
python -m scripts.seed --admin-email admin@example.com --admin-password "<choose one>"
python -m scripts.seed_demo
python -m scripts.seed_access_demo
python -m scripts.seed_secretarial_demo
python -m scripts.seed_secretarial_practice
python -m scripts.seed_advisor_demo
python -m scripts.seed_practice_levels_demo
python -m scripts.seed_demo_accounts      # last: one login per role, and every mobile number
```

`seed_demo_accounts` can be run again at any time. It puts each role login back to its one role, this
password and no "own documents only" limit, and numbers every demo login that exists. It lists the
logins whose seed has not run yet.

## 10. Troubleshooting

| What you see | Why, and what to do |
|---|---|
| A listed login is refused | You may be on the Docker backend, which has its own database: use the local stack (`.\dev.cmd start`). Otherwise run that login's seed (section 9). |
| "Too many attempts" | 10 sign-ins a minute from one machine, or 5 wrong passwords for that email (15 minutes). Wait. |
| Mobile sign-in: "no active account has this mobile number confirmed" | Run `python -m scripts.seed_demo_accounts`. If it notes that codes are not simulated, `OTP_DELIVERY` in `backend/.env` is set to something other than empty or `simulated`. |
| "Ask again in 60 seconds" | One code a minute per number. |
| "Sign-in by mobile number is not available yet" | Codes are switched off on this server (`OTP_DELIVERY` or `ENVIRONMENT`). Use email and password. |
