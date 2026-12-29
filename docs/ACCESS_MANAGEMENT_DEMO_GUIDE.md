# Access management: test and demo guide

> **For:** whoever tests or demonstrates who can do what in OptiERP: built-in roles per module,
> what one role alone can and cannot do, the Team grid, menus that show only what a person can
> use, customising a built-in role, and a CA/CS practice's own roles and per-client levels.
>
> Scenarios A1–A17 and A23–A35 run on the seeded demo company **Mango Appliances Demo**, A18–A22 on
> the demo practice **Verma & Co Demo** and its two clients. Every step and figure below was run on
> 2026-12-08 (A1–A22), 2026-12-09 (A23–A29), 2026-12-11 (A30–A32) and 2026-12-29 (A33–A35) on the
> local stack. Update this guide whenever access
> management changes. How it is built:
> [USER_AND_ACCESS_MANAGEMENT_PLAN.md](USER_AND_ACCESS_MANAGEMENT_PLAN.md).

| Phase | What it adds | Status | Scenarios |
|---|---|---|---|
| 0. Groundwork | Roles classified; built-in roles can read what their forms need; delegated roles cannot be given by hand; guard tests | **Built** | A1–A5 |
| 1. Built-in role set and Team grid | Manufacturing User, Viewer; presets; module × level grid on Team; "What can they do?" | **Built** | A6–A9 |
| 2. Permission-aware UI | Launcher, menus and buttons show only what you can use; a "no access" page says who to ask | **Built** | A10–A13 |
| 3. Customise built-in roles | An owner changes what a built-in role may do in their company; reset to default; new screens in a release flagged | **Built** | A14–A17 |
| 4. CA/CS firm roles and client levels | Practice manager and Article; View / Prepare / Full per person per client, never beyond what a business granted | **Built** | A18–A22 |
| 5. Close the access gaps | Submit, Cancel and follow-on buttons inside a document; reports and settings pages by role; download an access review | **Built** | A23–A26 |
| 6. Own documents only | An owner limits a person to the sales or purchase documents they raised, enforced by the database | **Built** | A27–A29 |
| Role preview | Before saving, the New User form and Team show what the roles ticked add up to: module by module, every action, which role gives what, and warnings; clearer role descriptions | **Built** | A30–A32 |
| Personal data | Sales Manager, Accounts Manager, the Company Secretary and the practice managers see contact, PAN and bank details; the Company Secretary also sees DIN, date of birth and KYC. Everyone else sees them blank, on every screen, export and save | **Built** (migration 0156) | A33–A35 |

---

## 1. What you can show

| # | Scenario | Login | Changes data? |
|---|---|---|---|
| A1 | A store keeper raises a Delivery Note: the customer list loads | Suresh | No (unless you save) |
| A2 | The same store keeper is kept out of payments | Suresh | No |
| A3 | A production manager plans a Work Order: warehouses, BOMs and accounts load; customers do not | Priya | No |
| A4 | Only roles a person can be given are offered; advisor roles are refused | an owner | No (unless you create the user) |
| A5 | Removing someone ends their access on their next click | a business owner | Yes |
| A6 | The Team grid: give one person Sales User and Inventory Manager in two clicks | Meera | Yes (undo with the seed) |
| A7 | "What can they do?" explains a person's access module by module | Meera | No |
| A8 | Add a member from a preset, then adjust the grid | Meera | Yes |
| A9 | A shop-floor operator and a viewer do exactly what their roles say | Ravi, Neha | No |
| A10 | Each person's launcher shows only their modules | Suresh, Ravi, Neha, Meera | No |
| A11 | A screen you cannot open says so, and who to ask | Suresh, Ravi | No |
| A12 | Menus and New buttons follow the role | Ravi, Neha | No |
| A13 | A change on Team reaches the person's menus | Meera, Suresh | Yes (undo with the seed) |
| A14 | Setup → Roles: every built-in role, Default or Customised, and who holds it | Meera | No |
| A15 | Stop Sales Users raising quotations in this company; Sara loses the button | Meera, Sara | Yes (undo with Reset or the seed) |
| A16 | The rules a customised role keeps | Meera | No |
| A17 | Reset to default | Meera, Sara | Yes |
| A18 | A firm's Team: Partner, Practice manager, Staff, Article | Vikram | No |
| A19 | A practice manager sees every client and assigns, but has no Team | Kavya | Yes (undo with the seed) |
| A20 | View and Prepare on a managed client's books | Vikram, Rahul, Anil | No (unless you save a document) |
| A21 | A connected business sees each advisor's level | Vikram, Rosa, Rahul | Yes (undo with the seed) |
| A22 | An article is held to View or Prepare | Vikram | No |
| A33 | A manager sees a customer's and a supplier's email; a sales user, a viewer and the purchase manager see it blank | Maya, Sara, Neha, Purchase Manager | No |
| A34 | The Company Secretary sees directors' DIN, email and KYC and members' PAN; the CS Trainee sees them blank, in the export too | Company Secretary, CS Trainee | No |
| A35 | Setup → Roles says who sees personal details | Meera | No |

## 2. One-time setup

Use `127.0.0.1` in the browser, never `localhost` (on this machine `localhost` can reach a
different server, with a different database).

1. **Start the app** from the repository root: `.\dev.cmd start` (in cmd, `dev start`). Open
   **http://127.0.0.1:5173**.
2. **Bring the database up to date** (once), from `backend/`:

   ```
   alembic upgrade head
   ```

   It must reach `0156_personal_data_access` for A33–A35 (`0134_role_descriptions` is enough for
   A1–A32). The Docker image on port 8000 is older and has none of this until it is rebuilt. Then restart
   the backend (`.\dev.cmd restart backend`) so it runs the code that goes with 0156.
3. **Load the demo logins** (safe to run again), from `backend/`:

   ```
   python -m scripts.seed_access_demo
   ```

   It prints the logins in §3. It also marks Mango as a *business* if it has no organisation type:
   a practice setting left on Mango by the 2026-11-20 practice trial sent every Mango login to the
   Practice page. And it puts any role Mango has customised (A15) back to its default.

4. **Load the demo practice** for A18–A22 (safe to run again), from `backend/`:

   ```
   python -m scripts.seed_practice_levels_demo
   ```

   It makes the practice *Verma & Co Demo* with its team, a managed client *Lotus Garments Demo*,
   and a business *Rose Bakery Demo* connected to the practice, and puts the client teams back to
   the starting point in §3.

5. **Load one login per role** for A33–A34 (safe to run again), from `backend/`:

   ```
   python -m scripts.seed_demo_accounts
   ```

   It makes the role logins in §3 (and the others in [DEMO_ACCOUNTS.md](DEMO_ACCOUNTS.md)).

Sign-ins are limited to 10 a minute. Switching logins quickly can send you back to the sign-in
page: wait a minute.

## 3. Logins

Mango Appliances Demo, password `Demo!Pass123` for all of these:

| Who | Roles in Mango | Email |
|---|---|---|
| Suresh (store keeper) | Stock User only | `store@demo-erp.com` |
| Priya (production) | Manufacturing Manager only | `production@demo-erp.com` |
| Arun (bookkeeper) | Accounts User | `books@demo-erp.com` |
| Maya (manager) | Accounts, Stock, Purchase and Sales Manager | `manager@demo-erp.com` |
| Sara (sales) | Sales User and Stock User | `sales@demo-erp.com` |
| Meera (owner) | System Manager (owner) | `owner@demo-erp.com` |
| Ravi (shop floor) | Manufacturing User only | `floor@demo-erp.com` |
| Neha (auditor) | Viewer only | `auditor@demo-erp.com` |
| Karan (sales rep) | Sales User, **own sales documents only** | `rep@demo-erp.com` |

`seed_access_demo` creates Suresh, Priya, Meera, Ravi, Neha and Karan. Arun, Maya and Sara come from the
main demo seed.

One login per role, also in Mango and also `Demo!Pass123` (from `seed_demo_accounts`, §2 step 5; the
full list is in [DEMO_ACCOUNTS.md](DEMO_ACCOUNTS.md)). A33–A34 use these:

| Role | Email | Personal data |
|---|---|---|
| Purchase Manager | `purchase.manager@demo-erp.com` | Hidden |
| Company Secretary | `company.secretary@demo-erp.com` | Shown, with DIN, date of birth and KYC |
| CS Associate | `cs.associate@demo-erp.com` | Hidden |
| CS Trainee | `cs.trainee@demo-erp.com` | Hidden |

**Verma & Co Demo** (A18–A22), password `Demo@12345` for all of these:

| Who | Firm profile | Email | Starting point |
|---|---|---|---|
| Vikram (partner) | Partner | `partner@verma.example.com` | Every client, always Full |
| Kavya (manager) | Practice manager | `manager@verma.example.com` | Sees every client; on no team |
| Rahul (staff) | Staff | `staff@verma.example.com` | Lotus at **View**, Rose at **Full** |
| Anil (article) | Article | `article@verma.example.com` | Lotus at **Prepare**, Rose at **Prepare** |
| Rosa (Rose Bakery owner) | — | `owner@rosebakery.example.com` | Owner of the connected business |

Owners for A4 and A5: **Meera** for Mango, or any owner from
[ADVISOR_CONSENT_DEMO_GUIDE.md](ADVISOR_CONSENT_DEMO_GUIDE.md) §3, such as
`owner@bharatretail.example.com` or the partner `ca@kapoor.example.com` (both `Demo@12345`).

## 4. Scenarios

### A1. A store keeper raises a Delivery Note

1. Sign in as **Suresh** (`store@demo-erp.com`). The launcher opens on Mango Appliances Demo.
2. **Inventory → Delivery Note → New** (or go to `/delivery-notes/new`).
3. Open **Customer**: all 14 Mango customers are listed (ABC Retail Pvt Ltd2, Acme Home Stores,
   Globex Retail, Hooli Appliances, …, Wayne Distributors). **Source Warehouse** lists Main
   Location, Main Store and Showroom; the **Address & Contact** tab has the customer's addresses
   and contacts; **Company** is filled in.

*Point out:* before this release a Stock User could create Delivery Notes and Purchase Receipts
but could not read customers, suppliers, addresses, contacts or even the company, so the form
opened with empty lists. Every built-in role now reads the masters its forms pick from, and a test
(`tests/unit/test_permission_catalogue.py`) fails the build if a new form forgets one. Reading a
customer does not show its PII: phone, email and PAN stay masked unless a role is cleared for them
(Sales Manager and Accounts Manager are, since 29 Dec; the store keeper is not).

### A2. The same store keeper is kept out of payments

1. Still as Suresh, go to `/payment-entries` (or **Accounting → Payment Entries**).
2. Since Phase 2 there is no Accounting tile or menu for him, and typing the address opens a page
   that says *You don't have access to this. Your access here does not let you open Payment Entry
   records. If you need it, ask Administrator or Meera Owner to add it for you on Team.* (A11.)

*Point out:* Phase 0 gives each role what its own work needs and nothing more.

### A3. A production manager plans a Work Order

1. Sign in as **Priya** (`production@demo-erp.com`). **Manufacturing → Work Order → New Work
   Order**.
2. **BOM**, the warehouses and **Operating cost account** all have their lists.
3. Go to `/m/customer`: the "no access" page (*…does not let you open Customer records*). Priya holds
   no right to customers, and does not need one to make things.

*Point out:* a Manufacturing Manager used to be unable to read items, warehouses, suppliers or
accounts, so Work Orders, BOMs and subcontract jobs could not be planned without also giving
Stock Manager.

### A4. Only roles a person can be given are offered

1. Sign in as an owner (§3). Go to **Setup → Users → New User** (`/users/new`).
2. **Roles** lists the 15 roles a person can be given: Accounts Manager, Accounts User, Company
   Secretary, Compliance Reviewer, CS Associate, CS Trainee, Manufacturing Manager, Practice Staff,
   Purchase Manager, Purchase User, Sales Manager, Sales User, Stock Manager, Stock User, System
   Manager.

   Not listed: the ten *Delegated …* roles and *Practice Accountant* (they come from a CA/CS
   engagement or a practice's client assignment), and HR Manager, HR User, Projects Manager,
   Quality Manager, Support Team and Employee (no module uses them yet).
3. *(Optional, for an audience that reads APIs)* Ask the API for one of them anyway, in
   **http://127.0.0.1:8000/docs** → `POST /api/v1/users` with `"roles": ["Stock User",
   "Delegated CA Bookkeeping"]`: **422**, *These roles cannot be given by hand: Delegated CA
   Bookkeeping. Access for an advisor comes from their engagement, and for practice staff from
   their client assignments.*

*Point out:* an advisor role given by hand would be explained by no consent and would vanish at
the next re-sync of the engagement. Now it cannot happen. `GET /api/v1/roles` shows each role's
**kind** (owner, module, extra, practice, delegated, projected, inactive), **module** and **level**
(manager / user): the Team grid in Phase 1 is built from these.

### A5. Removing someone ends their access on their next click

Use a business owner, such as `owner@bharatretail.example.com` (`Demo@12345`, from the advisor
demo).

1. As the owner, **Team → Add member**: any name, a new email, profile **Data entry**, **Give a
   temporary password**. Sign that person in in a private window (they are asked to choose their
   own password first) and open **Sales Invoices**.
2. Back as the owner, **Team** → the member → **Remove**.
3. In the private window, open any other page: the member is sent straight back to the sign-in
   page.
4. Sign in as the member again: *User account is disabled*. Their account belonged to no other
   organisation, so removing them closed it and revoked every session it had.

*Point out:* roles are re-read on every request, so access ends at once, not when the 15-minute
token expires. Someone who also works for another organisation keeps that access and their
sessions; only this organisation's roles go.

### A6. The Team grid: Sales User and Inventory Manager in two clicks

1. Sign in as **Meera** (`owner@demo-erp.com`). **Setup → Team**.
2. The **Access** column reads each person's access in words: *Owner*, *Accountant* (Maya),
   *Accounts assistant* (Arun), *Store keeper* (Suresh), *Production operator* (Ravi), *Viewer*
   (Neha), and for anyone whose roles match no preset, the roles themselves: *Sales User, Stock User*
   (Sara), *Manufacturing Manager* (Priya).
3. On Suresh's row, **Change**. The grid opens with the preset *Store keeper* and Inventory at
   **User**.
4. Click **Sales → User** and **Inventory → Manager**. The preset box turns to *Custom (chosen
   below)*. **Save**: *Access for Suresh Store keeper changed. It applies from their next click.* His
   row now reads *Sales User, Stock Manager*.
5. *(Optional)* Sign in as Suresh in a private window: **Quotations**, **Sales Orders**, **Delivery
   Notes** and **Stock Reconciliation** open; **Payment Entries** and **Purchase Invoices** still say
   he has no access.

*Point out:* one person can hold any mix; nobody had to invent a "sales-and-stores" role. Each row
has the same two levels everywhere: **User** enters and submits, **Manager** also cancels, deletes drafts and
sets up. Ticking **Owner** greys out the grid: an owner has everything, so it is saved alone. You
cannot take Owner away from the last owner.

### A7. "What can they do?"

1. On Team, Suresh's row → **What can they do?**
2. Each module with a badge: after A6, *Sales: Enter, Purchase: Manage, Inventory: Manage, Accounts:
   Enter…*. Before A6 (just Store keeper) it is *Sales: Looks up its lists, Purchase: Enter, Inventory:
   Enter*. Open **Inventory** to see each document and what he may do with it, such as *Delivery
   Note: view, create, edit, submit, print, email, reports* and no *cancel*.
3. The last line says whether personal details (phone, email, PAN, bank) stay masked for him.

*Point out:* the badges come from the permissions themselves, not from the role names, so they stay
true when roles are customised (Phase 3). *Looks up its lists* means he reads customers only so his
Delivery Note can pick one. *Purchase: Enter* because a store keeper raises Material Requests, which
belong to Purchase.

### A8. Add a member from a preset, then adjust

1. On Team, **+ Add member**: a name and a new email.
2. **Start from a preset** → *Purchase executive*. The grid fills in: Purchase at **User**.
3. Adjust if you like (for example **Inventory → User**: the preset box turns to *Custom*).
4. **Set a temporary password** → **Add member**, then **Done**. The new row reads *Purchase
   executive* (or the roles you chose).

*Point out:* a preset only fills in the grid; what is saved is the roles, which you can change at any
time. The presets: Owner, Accountant, Data entry, Accounts assistant, Sales executive, Purchase
executive, Store keeper, Production supervisor, Production operator, Company secretary (in-house),
Viewer. A CA or CS firm's Team has its own: Partner, Practice manager, Staff and Article (A18).

### A9. A shop-floor operator and a viewer

1. Sign in as **Ravi** (`floor@demo-erp.com`, Manufacturing User). **Work Orders**, **Job Cards**
   and **BOMs** open; he can raise and submit Work Orders and Job Cards. A **New BOM** save is
   refused: he reads BOMs, the manager writes them. `/m/customer` shows nothing.
2. Sign in as **Neha** (`auditor@demo-erp.com`, Viewer). **Sales Invoices**, **Purchase Orders**,
   **Journal Entries**, **Work Orders** all open and print. Saving a new invoice is refused, and
   **Team** is not hers to see.

*Point out:* Manufacturing used to have only a Manager role, so a machine operator got everything or
nothing. Viewer suits a partner, an investor or an internal auditor: everything the business records,
nothing it can change, and customers' personal details masked.

### A10. Each person's launcher shows only their modules

Sign in as each in turn (wait a minute between sign-ins if you are sent back to sign-in, §2):

| Login | Launcher tiles (after *Getting started*) |
|---|---|
| Suresh (Stock User) | Purchase, Inventory, Reports |
| Ravi (Manufacturing User) | Inventory, Manufacturing, Reports |
| Neha (Viewer) | Sales, Purchase, Inventory, Manufacturing, Accounting, Taxation, Assets, Reports |
| Meera (owner) | Advisors, Team, and every module including Secretarial, Data Migration and Setup |

*Point out:* Suresh sees **Purchase** because he raises Material Requests, which belong to Purchase.
He does not see **Sales** although he reads customers: reading a list that his Delivery Note picks
from is not working in Sales. A tile appears when a person works with the module's own documents.

### A11. A screen you cannot open says so, and who to ask

1. As **Suresh**, type `/payment-entries` in the address bar: *You don't have access to this. Your
   access here does not let you open Payment Entry records. If you need it, ask Administrator or Meera
   Owner to add it for you on Team.* **Back to home** returns to the launcher.
2. `/selling`: *…does not let you open the Sales module.*
3. As **Ravi**, `/m/customer`: *…does not let you open Customer records.*

*Point out:* the names are the owners of this company, so the person knows whom to ask. The server
still refuses the data itself; the page only spares the person a screen of errors.

### A12. Menus and New buttons follow the role

1. As **Ravi**, open **Manufacturing**: the side menu lists BOM, Work Order, Job Card, Production
   Plan and the rest he can read. **Work Orders** has **New Work Order**; **BOM** has none (he reads
   BOMs; the manager writes them).
2. As **Neha**, open **Accounting → Sales Invoices** and **Journal Entries**: the lists are there,
   with no **New** button anywhere. **Setup** has no tile, and `/users` gives the no-access page.
3. As **Suresh**, **Inventory → Stock Entry**: **New Stock Entry** is there.

*Point out:* the buttons are worked out from the same permissions the server checks, so a button
that shows will work. Covered so far: the New button on every main list (invoices, orders,
quotations, deliveries and receipts, payments, journals, stock, manufacturing, assets, budgets,
subscriptions, masters). The buttons inside a document follow too (A23).

### A13. A change on Team reaches the person's menus

1. As **Meera**, Team → Suresh → **Change** → **Accounts → User** → **Save**.
2. In Suresh's window, reload the page (or just keep working: the app checks again within a
   minute). **Accounting** joins his launcher, and `/payment-entries` opens with **New Payment**.
3. Put him back: `python -m scripts.seed_access_demo`.

*Point out:* nobody signs out and in again. The server applies the change on the very next request;
the menus follow on the next page load.

### A14. Setup → Roles

1. Sign in as **Meera** (`owner@demo-erp.com`). **Setup → Roles** (or `/roles`).
2. The built-in roles a company can change, grouped by module: *Sales* (Sales Manager, Sales User),
   *Purchase*, *Inventory*, *Manufacturing*, *Accounts*, *Secretarial*, and *Across modules*
   (Viewer and the other extras). Each shows how many people in Mango hold it and a **Default**
   badge.
3. System Manager is not in the list: owners always have everything. Nor are the advisor roles: a
   CA or CS gets those from the client's consent, never from a role screen.

*Point out:* a small business starts from roles that already work; this screen is for the one thing
they want done differently, not for building roles from nothing. Anyone who is not an owner gets
the plain list of roles, with nothing to change.

### A15. Stop Sales Users raising quotations

Suppose in this business quotations go through the sales manager.

1. As **Meera**, Roles → **Sales User**. The top says what the role does in plain words (*Creates and
   submits Contribution Margin Plan, Delivery Note, Quotation, Sales Order.*, *Cannot cancel or
   delete anything.*, *Personal details stay masked.*) and that 1 person (Sara) holds it.
2. Under **Sales**, the **Quotation** row: untick **Create**, **Edit** and **Submit**. The row turns
   violet and offers **use default**. Leave **View** and **Print**.
3. **Why**: *Quotations go through the sales manager*. **Save**: the confirmation names how many
   people hold the role. The badge turns **Customised**, and the summary no longer lists Quotation
   under *Creates and submits*.
4. Sign in as **Sara** (`sales@demo-erp.com`). **Selling → Quotations**: the list is there, with no
   **New Quotation**. Typing `/quotations/new` gives the no-access page. **Sales Orders** still has
   its **New** button.
*Point out:* the change applies from Sara's next click; she does not sign out. Only Mango changed:
Sales Users in any other company keep the shipped default. The change and its
reason are kept in the audit log (as *Role Permission*, with the access before and after).

### A16. The rules a customised role keeps

As **Meera**, on Roles → **Sales User**:

1. Untick **View** on **Customer** (under *Sales*). It is refused: *Quotation needs to view
   Customer: its form picks from it.* A role that writes a document must be able to read what its
   form picks from.
2. Untick **View** on **Company**: *Every role views the company.*
3. Tick **Create** on **Customer Group** (the role only views it): the role may now add customer
   groups. Ticking Create, Edit or Submit always brings View, and if the document's form picks from
   lists the role cannot see, those get View too and the page says which.
4. Rows only show the actions that document has: a master such as **Warehouse** has no Submit box.
5. **Team** and **Users** are not in the grid at all: managing people stays with owners. Nor are the
   practice documents of a CA or CS firm: who sees which client comes from client assignments.

*Point out:* the server checks the same rules again on save, so a role cannot be saved in a state
where its own forms would fail. Leave without saving to drop the changes.

### A17. Reset to default

1. As **Meera**, Roles → **Sales User** (after A15) → **Reset to default** → confirm. The badge is back
   to **Default**, and so is every box.
2. As **Sara**, reload **Quotations**: **New Quotation** is back.

*Point out:* reset drops the company's copy; from then on the role follows the shipped default
again, including whatever later releases add to it. The reset is in the audit log too.

**When a release adds screens.** If an update gives a built-in role a new document (say a new
master), companies that kept the default get it at once. A company that customised the role gets it
too, with the default's actions, so the new screen works for their staff; the Roles list shows
*1 new* on that role and the row is marked **New** for the owner to review. A document the owner
took out of the role stays out. Saving the role clears the mark. (Engineers: this runs in
`python -m scripts.seed` after a migration; `test_rls_role_customisation` shows it.)

### A18. A firm's Team

1. Sign in as **Vikram** (`partner@verma.example.com`). **Practice → Team**.
2. The page lists the four firm profiles with a line on each: Partner, Practice manager, Staff,
   Article. Kavya's row reads *Practice manager*, Rahul's *Staff*, Anil's *Article*; each row's
   profile can be changed there, and **+ Add member** offers the same four.

*Point out:* a practice used to have Partner and Staff only, so everyone who was not a partner
could do everything on every client they were given. Now the firm says how far each person goes,
client by client (A20).

### A19. A practice manager

1. Sign in as **Kavya** (`manager@verma.example.com`). **Practice** lists both clients, Lotus and
   Rose, though she is on neither team. There is no **Add client** button and no **Team** in the
   menu: adding clients and managing the firm's people stay with partners.
2. Open **Lotus Garments Demo** → **Open books**: *Add yourself to this client's team to open its
   records.*
3. **Details** → *Who works on this client*: the boxes and levels are hers to change. Set Rahul to
   **Prepare** → **Save team**: *Saved…*
4. Tick **Kavya Manager** herself, level **Full** → **Save team**. **Open books** now opens Lotus's
   books.

*Point out:* the manager runs the client allocation without being a partner. Seeing a client is not
the same as working on it: she opens a client's records only once she is on its team, which leaves
a record of who worked where.

### A20. View and Prepare on a managed client

Lotus Garments Demo is *managed*: the practice keeps its books.

1. As **Vikram**, Lotus → **Details** → *Who works on this client*: Rahul at **View**, Anil at
   **Prepare** (run the seed again if A19 changed them). The note under the heading says what each
   level means.
2. Sign in as **Rahul** (`staff@verma.example.com`) → Lotus → **Open books** → in the menu,
   **Sales Invoice** and **Journal Entry**: the lists and every document open and print; there is no
   **New** button. (*Team* is not in a practice member's menu either.)
3. Sign in as **Anil** (`article@verma.example.com`) → Lotus → **Open books** → **Sales Invoice**:
   **New Invoice** is there, and **New Journal Entry** under Journal Entry; he can fill in and save
   a draft. **Submit** on that draft is refused: a partner, or someone at Full, submits it.

*Point out:* View suits a reviewer or a new joiner; Prepare suits an article who does the data
entry while a senior checks and posts. The levels come from three built-in roles the practice
projects into the client's books (*Practice Viewer*, *Practice Preparer*, *Practice Accountant*);
nobody assigns those by hand. For a client's secretarial record, View is *CS Trainee* (reads) and
Prepare or Full is *CS Associate*.

### A21. A connected business sees each advisor's level

Rose Bakery Demo is a business on OptiERP that gave Verma & Co bookkeeping access.

1. Sign in as **Rosa** (`owner@rosebakery.example.com`) → **Advisors**. Under Verma & Co Demo:
   *People from Verma & Co Demo with access: Anil Article (Prepare), Vikram Verma (Full), Rahul Staff
   (Full)*.
2. As **Vikram**, **Practice → Rose Bakery Demo → Details**: set Rahul to **View** → **Save team**.
3. Rosa reloads **Advisors**: *Rahul Staff (View)*.
4. As **Rahul**, switch into Rose Bakery's books: journals and invoices open, nothing can be
   created.

*Point out:* the business decides what the practice may do at all; the practice decides how much of
that each of its people gets, and can only narrow it. Full is exactly what the business granted,
never more. The business sees every name and level, and can end the practice's access at any time.

### A22. An article is held to View or Prepare

1. As **Vikram**, Lotus → **Details**: Anil's level list offers **View** and **Prepare** only; Rahul's
   offers **Full** as well.
2. Anyone calling the API directly with Full for Anil gets *An article works at View or Prepare,
   not Full*.

*Point out:* an articled trainee never posts or cancels in a client's books, whatever a manager
picks. To let Anil post, a partner changes his profile on Team.

### A23. Buttons inside a document follow the role

Open the same two Mango invoices as each person: a submitted, unpaid one from **Accounting → Sales
Invoices** (status *Unpaid*), and a *Draft* one.

| Who | Unpaid invoice | Draft invoice | An open quotation (**Selling → Quotations**) |
|---|---|---|---|
| **Meera** (owner) | Receive Payment, Cancel | Submit | Create Sales Order, Cancel |
| **Arun** (Accounts User) | Receive Payment (no Cancel) | Submit | not in his menus |
| **Sara** (Sales User) | neither | no Submit | Create Sales Order (no Cancel) |
| **Neha** (Viewer) | neither | no Submit | neither |

Print, PDF and email stay for everyone who can open the document.

*Point out:* each button needs exactly what the server checks: Cancel needs *cancel* on the
invoice; *Receive Payment* needs the right to create a payment; *Create Sales Order* needs the
right to create one. Arun's Accounts User role enters and submits but never cancels (only a
Manager undoes), so he is not offered Cancel. The same holds on orders, deliveries, receipts, stock
documents, BOMs, work orders, job cards, quality inspections, subcontracting, assets, the
income-tax computation, and Save / Delete on masters (**Setup → Masters**).

### A24. Reports follow the role, report by report

1. As **Sara**, open **Accounting → Financial Reports** (`/reports`): the menu lists Customer
   Ledger, Receivables Summary, Receivables Ageing, Collection Period, Sales Register and Gross
   Profit only, and the page opens on Customer Ledger. No P&L, balance sheet or trial balance.
2. As **Arun**, the same page lists the statements, ledgers, registers and receivables/payables,
   but not **Budget Variance** (he reads budgets; reporting on them is a manager's).
3. As **Suresh**, `/reports` gives the no-access page; **Inventory → Stock Balance** opens.

*Point out:* each report says which permission its numbers need, and the menu is built from that.
Typing a report's address does not get round it: the server refuses the report as before.

### A25. Settings and work pages follow the role

1. As **Suresh**, the Inventory workspace offers **Reorder** and **Stock Balance**;
   `/manufacturing-settings` and `/chart-of-accounts` give the no-access page.
2. As **Ravi**, **Manufacturing settings** and **Manufacturing Reports** open (he works with work
   orders); `/payment-reconciliation` gives the no-access page.

*Point out:* settings pages open for whoever may read what they show; saving still needs more,
and the server refuses a save from someone who may only read.

### A26. Download an access review

1. As **Meera**, open **Team** → **Download access review**. A file
   `access-review-mango-appliances-demo-<date>.csv` downloads.
2. Open it in a spreadsheet: one row per person, with **On** (*Team*, or *Advisor: <firm>* for an
   outside firm's people), **Status**, **Roles**, **Customised here** (roles this company changed
   in Setup → Roles), **Last sign-in**, **Sees personal data in**, and a column per module saying
   *Everything*, *Manage*, *Enter*, *View* or *Look up*.
3. Check Sara's row: *Sales User; Stock User*, Sales *Enter*, Inventory *Enter*. Neha's row says
   *View* for Sales through Assets. The advisor row from OptiReach Demo Pvt Ltd says *Active (Full)*.
4. After A15 (Sales User customised), download again: Sara's **Customised here** says *Sales User*.
5. As **Sara**, Team has no download button; calling `/api/v1/organisation/access-review` directly
   is refused.

*Point out:* the module columns are the same words as *What can they do?* on Team, worked out from
the same rows the server checks. Every download is recorded in the audit log (doctype *Access
Review*). For a practice, a partner's file also has **Assigned clients**.

### A27. A sales rep sees only the documents he raised

1. As **Karan**, open **Sales → Quotations**. A line reads *Showing only the documents you raised*,
   and the list is empty: Mango's quotations were raised by others.
2. **New Quotation** → any customer and item → **Save**. Back on the list, his quotation is the
   only one.
3. **Accounting → Sales Invoices**: the same line, and no invoices (Mango's 43 were raised by
   others).
4. Paste the address of one of Mango's invoices (open it as Meera first to copy it): Karan gets
   *This document is not available*, as for another company's.
5. As **Sara** (Sales User too, not limited), **Quotations** lists Mango's two and Karan's.

*Point out:* it is the database that leaves the others out, like it keeps companies apart, so the
list, the document page, "get items from", reports and exports all agree; there is no screen where
another rep's quotation slips through.

### A28. The owner switches it on and off on Team

1. As **Meera**, **Team**: Karan's row has the badge *Own sales documents only*.
2. **Change** on Sara: below the grid, **Only the documents they raised** offers *Sales documents*
   and *Purchase documents*. Tick **Sales documents** → **Save**. Sara's row gets the badge.
3. In Sara's window, open **Quotations** again: the line appears and only her own are left
   (none, in the demo data). No sign-out needed.
4. Untick it (or run `python -m scripts.seed_access_demo`) and Sara sees everything again.

*Point out:* an owner always sees every document (the server refuses to limit one), and a
practice's staff are limited per client instead (A20).

### A29. Where it shows

1. As **Meera**, Team → Karan → **What can they do?**: *Sees only the documents they raised in:
   Sales documents.*
2. **Download access review** (A26): Karan's **Own documents only** column says *Sales documents*.
3. Every change is in the audit log (doctype *Member Document Scope*, before and after).

### A30. Choosing roles shows what they add up to

1. As **Meera**, **Setup → Users → New**. The roles are grouped: *Runs the business* (System
   Manager), *By module* (Manager beside User for each module), *Extra roles*, and a folded *For a
   CA or CS practice's own team*. Each role says who it is for, e.g. Sales User: *A salesperson:
   raises quotations, sales orders and deliveries, and drafts invoices; cannot cancel or delete
   anything, and sees customers' contact details hidden.*
2. With nothing ticked, the panel on the right says *No role ticked yet. Without one they can sign
   in but open nothing.*
3. Tick **Sales User**. The panel shows **Sales**, **Inventory**, **Accounts** and **Setup** at
   **Enter**, **Taxation** at **View**, each *From Sales User*, with a legend of what each level
   means. Under Accounts: *Drafts only, cannot submit: Sales Invoice*. Under Sales: *Creates and
   submits: Contribution Margin Plan, Quotation, Sales Order* and *Cannot cancel or delete:
   any document here*.
4. Click **Accounts** → *Every action, document by document*: a table with Sales Invoice (View,
   Create, Print, Reports ticked; no Submit column because nobody here may submit) and the lists
   it reads.
5. Below the modules: *No access to: Purchase, Manufacturing, Assets, Secretarial, Data Migration*
   and *Personal details (phone, email, PAN, bank) stay masked for them.* At the bottom, *Role by
   role* gives Sales User's summary in plain words.

*Point out:* the server works this out exactly as it will check it once saved; nothing is saved
until **Create User**.

### A31. Warnings before saving

1. Continuing A30, also tick **Sales Manager**. Amber: *Sales User adds nothing: Sales Manager
   already allows everything it does.* Sales goes to **Manage**; *Role by role* marks Sales User
   *adds nothing*.
2. Tick **System Manager**: a violet notice, *Everything, like the owner*, and *System Manager
   already gives everything, so the other roles add nothing.*
3. Untick all three. Open *For a CA or CS practice's own team* and tick **Practice Staff**: *Practice
   Staff is for a CA or CS practice. In a business it opens no records.*
4. **Cancel**: nothing was created.

### A32. The same panel on Team, and a customised role

1. As **Meera**, **Team → + Add member**. Under the grid, the same panel follows the preset and
   every change of level: *Data entry* shows Sales, Purchase, Inventory, Accounts, Assets and Setup
   at **Enter**, and Taxation and Data Migration at **View**. Close it.
2. **Change** on Suresh: the panel shows what Stock User gives him today (Purchase and Inventory at
   **Enter**; Sales, Taxation and Setup at **Looks up**). Set Sales to *User*: Sales and Accounts
   join at **Enter** before you decide. **Cancel** leaves him as he was.
3. After A15 (Sales User customised so it cannot raise quotations), tick Sales User again in A30:
   *Role by role* marks it *changed for this company*, and Quotation no longer has Create in the
   Sales table.

*Point out:* the panel answers "what would they be able to do?" before saving; *What can they do?*
on Team (A7) answers it afterwards, and the two always agree.

### A33. Who sees a customer's and a supplier's email

1. As **Maya**, **Sales → Customer → Globex Retail**. The email reads `globexretail@example.com`.
2. As **Sara** (Sales User), the same customer: the email field is blank. As **Neha** (Viewer): blank.
3. As **Maya**, **Purchases → Supplier → Tyrell Plastics**: `tyrellplastics@example.com`.
4. As the **Purchase Manager** (`purchase.manager@demo-erp.com`), the same supplier: blank.

*Point out:* Maya sees it because she holds Sales Manager and Accounts Manager; holding Purchase
Manager too adds nothing here. A blank is a hidden value, not an empty one: the record still has it,
and saving the form leaves it alone. The Purchase Manager seeing supplier contacts blank is a choice
made with this release (only the Sales and Accounts Managers were asked for). To change it for one
company, tick **Personal** on Supplier for Purchase Manager in Setup → Roles (as in A15).

### A34. Directors, KYC and the register of members

1. As the **Company Secretary** (`company.secretary@demo-erp.com`), open **Secretarial** and pick
   **Mango Appliances Demo** under *Working on* at the top of the menu.
2. **Registers → Directors & KMP**: Priya Sharma, Managing Director, DIN `07123456`.
3. **Registers → Director KYC**: Priya Sharma with her DIN, `priya.sharma@mangoappliances.com` and
   KYC *verified*.
4. **Registers → Members**: Rahul Mehta, PAN `AABPM5678D`. **Export Excel** has the PAN too.
5. Sign in as the **CS Trainee** (`cs.trainee@demo-erp.com`) and repeat 1–4. Priya Sharma and Rahul
   Mehta are listed, but the DIN shows *–*, and the email, KYC status and PAN are blank, on screen
   and in the export. The next DIR-3 KYC date (*Calendar row: 2026-06-30*) still shows: it is the
   company's deadline, not personal data.

*Point out:* the Company Secretary (and an appointed CS on Delegated CS Secretarial) is the only one
who sees the KYC tier: DIN, date of birth and KYC. The CS Associate and Compliance Reviewer see
neither tier. Only the Company Secretary may issue a certified true copy, so masking DINs from the
others does not leave one unsigned.

### A35. Setup → Roles says who sees personal details

1. As **Meera**, **Setup → Roles → Sales Manager**: *Sees personal details on Address, Business
   Contact, Company, Contact, Customer, Document Capture, Sales Invoice, Shareholder.*
2. **Sales User** and **CS Trainee**: *Personal details stay masked.*
3. **Accounts Manager**: *Sees personal details on Address, Bank, Bank Account, Business Contact,
   Company, Contact, Customer, Document Capture and 7 more.*
4. **Company Secretary**: *Sees personal details on Company, Practice Client, Secretarial Auditor,
   Secretarial Beneficial Owner, Secretarial Certified True Copy, Secretarial DSC, Secretarial
   Entity, Secretarial Meeting and 2 more.* (The other two are Member and Person.)

*Point out:* the role descriptions on the New User form (A30) say the same in words, and there is no
Amend column any more: cancelling and creating a new document is how a submitted one is corrected.

## 5. For engineers: what the build checks

Run from `backend/`:

| Test | What it guarantees |
|---|---|
| `tests/unit/test_permission_catalogue.py` | Every doctype the code checks is in `app/core/permission_catalogue.py` with a module; none is stale; every built-in role that can change a document can read its prerequisites; every assignable role reads the company |
| `tests/unit/test_route_gating.py` | Every API route checks a permission or is listed with a reason (public link, self, owner-only, platform admin, helper) |
| `tests/unit/test_role_classification.py` | Every role in `data/seeds/roles.json` is classified; migration 0129 and the seed agree |
| `tests/rls/test_rls_access_management.py` | Under real row-level security: refused roles, the store keeper's reads, the OCR gate, closing a removed account |
| `tests/unit/test_role_classification.py` (Phase 1 part) | Every module with a Manager has a User; a User never holds more than its Manager; a User cannot cancel or delete a submitted document; migration 0130 and the seed agree |
| `tests/unit/test_team_access.py` | Presets give only grid roles and are distinct; the exact-match / owner / custom rule; a request takes a preset or roles, never both; the levels "What can they do?" shows |
| `tests/unit/test_route_access_map.py` | Every screen in `frontend/src/config/routeAccess.ts` names the doctype and action its own API checks, so a menu, tile or button never hides a screen someone may use |
| `tests/rls/test_rls_access_ui.py` | Under RLS: `GET /auth/me/access` says exactly what the server allows (owner, store keeper, viewer), and follows a Team change at once |
| `tests/rls/test_rls_team_grid.py` | Under RLS: grid options from the role classification; any mix of roles, shown as preset or custom; refused roles and the last-owner guard; Manufacturing User and Viewer; "What can they do?" for owner, member and stranger |
| `tests/unit/test_role_customisation_rules.py` | Every customisable role's shipped default passes the rules unchanged; an action brings read; forms keep what they pick from; every role reads the company; admin and practice documents are refused; actions a document lacks are refused; the plain-words summary |
| `tests/unit/test_member_levels.py` | Over every shape of grant (scope, rung, banking, services) and every level: the level never gives more than the grant, permission by permission; View changes nothing; Prepare never cancels or deletes and submits nothing in the books; the preparer roles are the full roles without posting; an article's highest level is Prepare |
| `tests/rls/test_rls_practice_levels.py` | Under RLS: View / Prepare / Full on a managed client project the viewer / preparer / accountant role and the CS role; a practice manager sees every client, assigns, has no Team, and opens a client only once on its team; on a connected business each level stays within the grant and the business sees each person's level; an article cannot be Full |
| `tests/unit/test_document_action_buttons.py` | Every Submit, Cancel or Amend button on any screen is shown under a permission check (`access.can`, `perms.can`, or a `canX` computed that calls one); the scan finds the 13 main document screens |
| `tests/unit/test_route_access_map.py` (Phase 5 part) | Reports and settings pages name what their API checks; `ROUTE_ANY_OF` (financial reports, GST settings) matches; every financial report's `needs` is what its API checks |
| `tests/rls/test_rls_access_review.py` | Under RLS: the review lists the team and the advisor but never another company; module columns equal *What can they do?*; customised roles flagged; owners and partners only; each download audited; a practice's assigned clients |
| `tests/unit/test_document_scopes.py` | Every limited document is a company table with an owner; migration 0133's tables are exactly the area map's, with policies for select, update and delete (never insert); the setting's format |
| `tests/rls/test_rls_own_documents.py` | Under RLS: a limited rep lists and opens only their own quotations, others' are *not found* (submit too) and new ones stay theirs; a colleague and the owner see all; shown on `/auth/me/access`, Team, *What can they do?* and the review; never an owner, owners and partners only, not in a practice; lifting it restores; both changes audited |
| `tests/unit/test_role_descriptions.py` | Migration 0134 and `data/seeds/roles.json` give every built-in role the same description; every role a person can be given has a reviewed one; CS Trainee is not described as drafting |
| `tests/rls/test_rls_access_preview.py` | Under RLS: the preview's levels equal *What can they do?* once the same roles are saved; documents apart from lists, drafts without submit; *adds nothing*, owner and practice warnings; a customised role previewed as its own company has it, not as another's; owners and partners only |
| `tests/rls/test_rls_role_customisation.py` | Under RLS: a customised role applies in its company only and reset restores the default, both audited; the rules and owner-only saving; a release adds a document to the default, flagged *new* on a customised copy and left out of it |
| `tests/unit/test_field_masking.py` | Personal and KYC fields are hidden from a caller without clearance and blanks sent back for them are not saved, on routes that answer models or plain dicts; every route with personal data checks a permission (or is listed with a reason), its doctype is marked sensitive, and a route answering plain dicts names its personal keys (or is listed with a reason) |
| `tests/unit/test_migration_0156.py` | Migration 0156 gives exactly the seed's personal-data, lookup and delete grants, turns amend off, merges duplicate rows and rewrites the descriptions; the downgrade undoes it |
| `tests/integration/test_field_masking_routes.py` | On a real database: customers, directors, the KYC tracker, the members register and its export, client requests and the tax registration show each tier only to whoever is cleared, and a save from a masked form keeps the hidden values |

## 6. Repeating a scenario

* **A1–A4** change nothing unless you save a document or create the user.
* **A5:** the removed member's account stays closed. Use a new email next time.
* **A6:** run `python -m scripts.seed_access_demo` to put Suresh back to Stock User.
* **A13:** run `python -m scripts.seed_access_demo` to put Suresh back to Stock User.
* **A8:** the new member stays; remove them on Team (their account is closed) and use a new email
  next time.
* **A15:** **Reset to default** on Sales User (A17), or run `python -m scripts.seed_access_demo`.
* `python -m scripts.seed_access_demo` puts Suresh, Priya, Meera, Ravi and Neha back to exactly the
  roles in §3, resets their passwords, and returns any customised role in Mango to its default.
* **A23–A26** change nothing (A26 adds an audit-log row per download).
* **A30–A32** change nothing unless you press **Create User** or **Save**.
* **A33–A35** change nothing (the export only downloads a file).
* **A27:** Karan's quotation stays (he sees it next time). **A28:** run `python -m scripts.seed_access_demo` to
  put the limits back to Karan alone.
* **A19–A21:** `python -m scripts.seed_practice_levels_demo` puts the Lotus and Rose teams back to
  the starting point in §3 (Kavya on neither).

## 7. Known limits to mention in a demo

* **Buttons are hidden, not greyed out with a reason**: someone who may not cancel simply sees no
  Cancel.
* **Business Reports** (the analytics catalogue) filters its own list on the server and is not in
  the route map; the financial reports page and the module report pages follow the role.
* **Settings pages open for anyone who may read what they show**; saving is refused by the server
  for someone who may only read.
* **Own documents only** covers sales and purchase documents, not payments, journal entries or stock
  entries; there is no way yet to hand a person's documents to someone else when they leave.
* **Getting started** and *Continue setting up* show to every member of a business, not just its
  owner.
* **New roles cannot be created**: an owner customises the built-in ones (A15). For a mix, give a
  person two roles on Team.
* **Customising changes the role for everyone who holds it in the company.** To treat one person
  differently, give them a different role.
* **No audit-log screen yet**: role changes are recorded, but only visible in the database
  (`audit_logs`, doctype *Role Permission*).
* **A practice's own roles cannot be customised** (Phase 3 covers business roles); the levels per
  client are how a practice narrows access.
* **One level per person per practice role for secretarial work:** someone at View on one managed
  entity and Prepare on another holds the stronger role for both (they still see only those two
  entities).
* **Prepare on a connected business keeps return work**: an article at Prepare on a business that
  chose GST or income-tax services can prepare those returns (and finalise the income-tax
  computation); posting in the books stays with Full.
* **The scan-to-rows button** (OCR) now needs the right to create one of the documents it fills
  (invoices, orders, quotations, delivery notes, receipts).
* **A hidden value shows blank**, not as *hidden*: on a form it looks like a field nobody filled in.
* **A search still finds a record by a hidden value**: a CS Trainee who types a DIN into Director
  KYC's search finds the director, though the DIN shows blank.
* **Documents print in full** for whoever may print them: invoice PDFs, statements and dunning
  letters, e-invoice and e-way bill JSON, the income-tax return, meeting papers. Masking them would
  make them wrong.
* **An appointed CA on Delegated TDS Returns or Delegated Income Tax sees PANs blank** (deductees on
  26Q and Form 16A, the company's on the tax registration). Give the role personal details on TDS
  Return or Income Tax Computation if they should see them.

## 8. If something does not work

| Symptom | Cause and fix |
|---|---|
| A Mango login opens the Practice page | Run `python -m scripts.seed_access_demo` (§2 step 3) |
| Suresh's customer list is empty | The database is older than 0129: `alembic upgrade head` from `backend/`, then reload |
| Team shows no grid, or Ravi / Neha cannot sign in | The database is older than 0130, or the seed was not run: §2 steps 2 and 3 |
| Verma or Rose logins are refused | Run `python -m scripts.seed_practice_levels_demo` (§2 step 4); the database must be at 0132 |
| Kavya gets *Add yourself to this client's team* | As designed (A19): tick her on the client's team first |
| Roles shows the plain table with nothing to open | You are not an owner of the company (sign in as Meera), or the database is older than 0131 |
| Sara still has New Quotation after A15 | Reload: the menus check again on page load or within a minute; the server already refuses the save |
| `store@` or `production@` is refused | Run `python -m scripts.seed_access_demo`; or you are on the Docker backend (port 8000 from Docker), which uses another database |
| Thrown back to the sign-in page at random | The sign-in rate limit (§2) |
| Karan sees every quotation | The database is older than 0133 (§2 step 2), or the seed was not run (§2 step 3) |
| A document opens as an empty *new* form | The frontend is older than 2026-12-09: a lookup list the person may not read stopped the page loading (fixed in Phase 5); reload after updating |
| The New User form shows roles in one plain grid with no panel | The frontend is older than 2026-12-11; reload after updating |
| Role descriptions still say *Manage sales* | The database is older than 0134 (§2 step 2) |
| The panel says *Only an owner or partner can give access* | You are signed in as someone who is not an owner of the open company |
| Sara still sees Cancel on an invoice | Reload: the menus and buttons check again on page load or within a minute |
| Maya sees Globex Retail's email blank, or the Company Secretary sees DIN blank | The database is older than 0156 (§2 step 2), or the backend was not restarted after upgrading |
| The CS Trainee sees DINs on Director KYC or PANs on Members | The backend is older than 2026-12-29: restart it after updating (`.\dev.cmd restart backend`) |
| Directors & KMP does not list Priya Sharma | Another entity is open: pick **Mango Appliances Demo** in the entity switcher |
| The Company Secretary or CS Trainee login is refused | Run `python -m scripts.seed_demo_accounts` (§2 step 5) |
