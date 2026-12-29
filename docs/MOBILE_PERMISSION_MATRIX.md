# Mobile app: role permission matrix (generated)

> **Generated** 2026-12-29 by `backend/scripts/export_mobile_reference.py` from `scripts/seed.py` (`seed_permission_matrix`) and `app/core/permission_catalogue.py`. Do not edit by hand: rerun the script. Companion to [MOBILE_APP_DEVELOPER_GUIDE.md](MOBILE_APP_DEVELOPER_GUIDE.md).
> These are the **defaults** on a new database. An owner can customise any business role for their company (Setup → Roles), and the server re-reads roles on every request, so the app must take what a person can do from `GET /auth/me/access`, never from this table.

## 1. Module level per role

Levels as `GET /auth/me/access` reports them: **manage** (can cancel or delete something in the module), **enter** (can create, edit or submit), **view** (reads its documents), **lookup** (reads only the lists other work picks from), **none**. An owner or partner is **full** everywhere.

### Business roles

| Role | Sales | Purchase | Inventory | Manufacturing | Accounts | Taxation | Assets | Secretarial | Data Migration | Practice | Setup |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Sales Manager | manage | none | manage | none | manage | view | none | none | view | none | manage |
| Sales User | enter | none | enter | none | enter | view | none | none | none | none | enter |
| Purchase Manager | manage | manage | manage | none | manage | view | none | none | view | none | manage |
| Purchase User | enter | enter | enter | none | enter | view | none | none | none | none | enter |
| Stock Manager | lookup | manage | manage | none | none | enter | none | none | view | none | lookup |
| Stock User | lookup | enter | enter | none | none | lookup | none | none | none | none | lookup |
| Manufacturing Manager | none | lookup | manage | manage | lookup | none | none | none | none | none | lookup |
| Manufacturing User | none | none | enter | enter | lookup | none | none | none | none | none | lookup |
| Accounts Manager | manage | enter | view | none | manage | manage | manage | manage | manage | enter | manage |
| Accounts User | enter | view | view | none | enter | view | enter | none | view | view | enter |
| Company Secretary | none | none | none | none | none | none | none | manage | none | enter | manage |
| CS Associate | none | none | none | none | none | none | none | enter | none | none | enter |
| CS Trainee | none | none | none | none | none | none | none | view | none | none | view |
| Compliance Reviewer | none | none | none | none | none | none | none | enter | none | none | view |
| Viewer | view | view | view | view | view | view | view | none | none | none | lookup |

### Practice (firm) roles, in the firm's own organisation

| Role | Sales | Purchase | Inventory | Manufacturing | Accounts | Taxation | Assets | Secretarial | Data Migration | Practice | Setup |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Practice Manager | none | none | none | none | none | none | none | none | none | enter | lookup |
| Practice Staff | none | none | none | none | none | none | none | none | none | enter | lookup |
| Practice Article | none | none | none | none | none | none | none | none | none | enter | lookup |

### Roles a firm person holds inside a client's organisation (projected; never assigned by hand)

| Role | Sales | Purchase | Inventory | Manufacturing | Accounts | Taxation | Assets | Secretarial | Data Migration | Practice | Setup |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Practice Accountant | manage | manage | manage | none | manage | manage | manage | manage | manage | enter | manage |
| Practice Preparer | enter | enter | enter | none | enter | enter | enter | enter | enter | enter | enter |
| Practice Viewer | view | view | view | none | view | view | view | view | view | view | lookup |
| Delegated CA Bookkeeping | manage | manage | manage | none | manage | enter | manage | manage | manage | enter | enter |
| Delegated CA Preparer | enter | enter | enter | none | enter | enter | enter | enter | enter | enter | enter |
| Delegated GST Returns | none | none | none | none | none | view | none | none | none | none | none |
| Delegated TDS Returns | none | none | none | none | none | view | none | none | none | none | none |
| Delegated Income Tax | none | none | none | none | none | enter | none | none | none | none | none |
| Delegated CS Secretarial | none | none | none | none | none | none | none | enter | none | none | enter |
| Delegated CS Observer | none | none | none | none | none | none | none | view | none | none | view |
| Delegated CS Facts | none | none | none | none | none | none | none | view | none | none | none |
| Delegated CS Reports | none | none | none | none | lookup | none | none | view | none | none | none |
| Delegated CS Ledger | none | none | none | none | view | none | none | view | none | none | none |
| Delegated CS Banking | none | none | none | none | view | none | none | none | none | none | none |

## 2. Business roles × document types

Action codes: **R** read, **C** create, **W** write, **D** delete, **S** submit, **X** cancel, **P** print, **E** email, **Q** report, **L** download, **O** export. **+pii** sees personal fields unmasked (PAN, phone, bank details); **+rst** sees restricted fields (KYC tier). **·** no access. Owner (System Manager) and a practice Partner hold every action on every document type and are not shown.

Column keys: **SM** Sales Manager, **SU** Sales User, **PM** Purchase Manager, **PU** Purchase User, **StM** Stock Manager, **StU** Stock User, **MfM** Manufacturing Manager, **MfU** Manufacturing User, **AM** Accounts Manager, **AU** Accounts User, **CoS** Company Secretary, **CSA** CS Associate, **CST** CS Trainee, **CR** Compliance Reviewer, **VW** Viewer. **(doc)** marks a submittable document (draft → submitted → cancelled).

### Sales

| Document type | SM | SU | PM | PU | StM | StU | MfM | MfU | AM | AU | CoS | CSA | CST | CR | VW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Quotation (doc) | RCWDSXPEQ | RCWSPEQ | · | · | · | · | · | · | · | · | · | · | · | · | RPQ |
| Sales Order (doc) | RCWDSXPEQ | RCWSPEQ | · | · | · | · | · | · | RQ | R | · | · | · | · | RPQ |
| Customer | RCWDQ +pii | RCWQ | · | · | R | R | · | · | RCWQ +pii | R | · | · | · | · | RQ |
| Customer Group | RCWDQ | RQ | · | · | · | · | · | · | R | · | · | · | · | · | RQ |
| Territory | RCWDQ | RQ | · | · | · | · | · | · | R | · | · | · | · | · | RQ |
| Sales Person | RCWDQ | RQ | · | · | · | · | · | · | · | · | · | · | · | · | RQ |
| Sales Partner | RCWDQ | RQ | · | · | · | · | · | · | · | · | · | · | · | · | RQ |
| Campaign | RCWDQ | RQ | · | · | · | · | · | · | · | · | · | · | · | · | RQ |
| Business Contact | RCWD +pii | RCW | RCWD | RCW | · | · | · | · | RCWD +pii | RCW | · | · | · | · | RQ |
| UTM Source | RCWDQ | RQ | · | · | · | · | · | · | · | · | · | · | · | · | RQ |
| Coupon Code | RCWDQ | RQ | · | · | · | · | · | · | · | · | · | · | · | · | RQ |
| Pricing Rule | RCWDQ | RQ | · | · | · | · | · | · | · | · | · | · | · | · | RQ |
| Promotional Scheme | RCWDQ | RQ | · | · | · | · | · | · | · | · | · | · | · | · | RQ |
| Shipping Rule | RCWDQ | RQ | · | · | · | · | · | · | · | · | · | · | · | · | RQ |
| Contribution Margin Plan (doc) | RCWDSXPEQ | RCWSPEQ | · | · | · | · | · | · | RQ | RQ | · | · | · | · | RPQ |
| Blanket Order | RCWDQ | RQ | · | · | · | · | · | · | · | · | · | · | · | · | RQ |
| Monthly Distribution | RCWDQ | RQ | · | · | · | · | · | · | R | R | · | · | · | · | RQ |

### Purchase

| Document type | SM | SU | PM | PU | StM | StU | MfM | MfU | AM | AU | CoS | CSA | CST | CR | VW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Material Request (doc) | · | · | RCWDSXPEQ | RCWSPEQ | RCWDSXPEQ | RCWSPEQ | · | · | · | · | · | · | · | · | RPQ |
| Request for Quotation (doc) | · | · | RCWDSXPEQ | RCWSPEQ | · | · | · | · | · | · | · | · | · | · | RPQ |
| Supplier Quotation (doc) | · | · | RCWDSXPEQ | RCWSPEQ | · | · | · | · | · | · | · | · | · | · | RPQ |
| Purchase Order (doc) | · | · | RCWDSXPEQ | RCWSPEQ | · | · | · | · | RQ | R | · | · | · | · | RPQ |
| Supplier | · | · | RCWDQ | RCWQ | R | R | R | · | RCWQ +pii | R | · | · | · | · | RQ |
| Supplier Group | · | · | RCWDQ | RCWQ | · | · | · | · | R | · | · | · | · | · | RQ |

### Inventory

| Document type | SM | SU | PM | PU | StM | StU | MfM | MfU | AM | AU | CoS | CSA | CST | CR | VW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Item | RQ | R | RQ | R | RCWQ | RQ | R | R | R | R | · | · | · | · | RQ |
| Item Group | · | · | · | · | RCW | R | · | · | · | · | · | · | · | · | RQ |
| Item Price | · | · | · | · | RCW | R | · | · | · | · | · | · | · | · | RQ |
| Price List | · | · | · | · | RCW | R | · | · | · | · | · | · | · | · | RQ |
| Item Alternative | · | · | · | · | RCWDQ | RCWQ | · | · | · | · | · | · | · | · | RQ |
| Product Bundle | RCWDQ | RQ | · | · | · | · | · | · | · | · | · | · | · | · | RQ |
| Warehouse | R | R | R | R | RCW | R | R | R | · | · | · | · | · | · | RQ |
| UOM | · | · | · | · | RCW | R | · | · | · | · | · | · | · | · | RQ |
| Batch | · | · | · | · | RCWDQ | RCWQ | · | · | · | · | · | · | · | · | RQ |
| Serial No | · | · | · | · | RQ | RQ | · | · | · | · | · | · | · | · | RQ |
| Service Credit | · | · | · | · | RCWQ | RCWQ | · | · | · | · | · | · | · | · | RQ |
| Stock Entry (doc) | · | · | · | · | RCWDSXPEQ | RCWSPEQ | RCWSPEQ | RCWSPEQ | · | · | · | · | · | · | RPQ |
| Stock Reconciliation (doc) | · | · | · | · | RCWDSXPEQ | RCWSPEQ | · | · | · | · | · | · | · | · | RPQ |
| Stock Ledger Entry | RQ | · | RQ | · | RQ | RQ | · | · | · | · | · | · | · | · | RQ |
| Delivery Note (doc) | RCWDSXPEQ | RCWSPEQ | · | · | RCWDSXPEQ | RCWSPEQ | · | · | RQ | R | · | · | · | · | RPQ |
| Purchase Receipt (doc) | · | · | RCWDSXPEQ | RCWSPEQ | RCWDSXPEQ | RCWSPEQ | · | · | RQ | R | · | · | · | · | RPQ |
| Quality Inspection (doc) | · | · | · | · | · | · | RCWDSXPEQ | RCWSPEQ | · | · | · | · | · | · | RPQ |

### Manufacturing

| Document type | SM | SU | PM | PU | StM | StU | MfM | MfU | AM | AU | CoS | CSA | CST | CR | VW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BOM (doc) | · | · | · | · | · | · | RCWDSXPEQ | RPQ | · | · | · | · | · | · | RPQ |
| Work Order (doc) | · | · | · | · | · | · | RCWDSXPEQ | RCWSPEQ | · | · | · | · | · | · | RPQ |
| Job Card (doc) | · | · | · | · | · | · | RCWDSXPEQ | RCWSPEQ | · | · | · | · | · | · | RPQ |
| Production Plan (doc) | · | · | · | · | · | · | RCWDSXPEQ | RPQ | · | · | · | · | · | · | RPQ |
| Routing | · | · | · | · | · | · | RCWDQ | RQ | · | · | · | · | · | · | RQ |
| Operation | · | · | · | · | · | · | RCWDQ | RQ | · | · | · | · | · | · | RQ |
| Workstation | · | · | · | · | · | · | RCWDQ | RQ | · | · | · | · | · | · | RQ |
| Subcontract Job (doc) | · | · | · | · | · | · | RCWDSXPEQ | RPQ | · | · | · | · | · | · | RPQ |

### Accounts

| Document type | SM | SU | PM | PU | StM | StU | MfM | MfU | AM | AU | CoS | CSA | CST | CR | VW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Sales Invoice (doc) | RCWDSXPEQ +pii | RCPQ | · | · | · | · | · | · | RCWDSXPEQ +pii | RCWSPEQ | · | · | · | · | RPQ |
| Purchase Invoice (doc) | · | · | RCWDSXPEQ | RCPQ | · | · | · | · | RCWDSXPEQ | RCWSPEQ | · | · | · | · | RPQ |
| Journal Entry (doc) | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWSPEQ | · | · | · | · | RPQ |
| Payment Entry (doc) | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWSPEQ | · | · | · | · | RPQ |
| Payment Request (doc) | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWSPEQ | · | · | · | · | RPQ |
| Period Closing Voucher (doc) | · | · | · | · | · | · | · | · | RCS | · | · | · | · | · | RPQ |
| GL Entry (doc) | · | · | · | · | · | · | · | · | RQ | RQ | · | · | · | · | RPQ |
| Account | · | · | · | · | · | · | R | R | RCWQ | RQ | · | · | · | · | RQ |
| Cost Center | R | R | R | R | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Fiscal Year | · | · | · | · | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Budget (doc) | · | · | · | · | · | · | · | · | RCWSXQ | R | · | · | · | · | RPQ |
| Bank | · | · | · | · | · | · | · | · | RCWDQ +pii | RQ | · | · | · | · | RQ |
| Bank Account | · | · | · | · | · | · | · | · | RCWDQ +pii | RQ | · | · | · | · | RQ |
| Bank Transaction | · | · | · | · | · | · | · | · | RCWDQ | RCWQ | · | · | · | · | RQ |
| Mode of Payment | · | · | · | · | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Payment Terms Template | R | R | R | R | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Terms Template | RCWDQ | RQ | R | R | · | · | · | · | R | R | · | · | · | · | RQ |
| Dunning Type | R | R | R | R | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Subscription | · | · | · | · | · | · | · | · | RCWDQ | RCWQ | · | · | · | · | RQ |
| Subscription Plan | R | R | R | R | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Recurring Commitment | · | · | · | · | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Currency Exchange | · | · | · | · | · | · | · | · | RCW | R | · | · | · | · | RQ |
| Share Transfer (doc) | · | · | · | · | · | · | · | · | RCWSXQ | RQ | · | · | · | · | RPQ |
| Share Type | R | R | R | R | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Shareholder | R +pii | R | R | R | · | · | · | · | RCWDQ +pii | RQ | · | · | · | · | RQ |

### Taxation

| Document type | SM | SU | PM | PU | StM | StU | MfM | MfU | AM | AU | CoS | CSA | CST | CR | VW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| GST Return (doc) | RQ | RQ | RQ | RQ | · | · | · | · | RCWSQ | RQ | · | · | · | · | RPQ |
| TDS Return (doc) | · | · | RQ | RQ | · | · | · | · | RCWSQ +pii | RQ | · | · | · | · | RPQ |
| Income Tax Computation (doc) | · | · | · | · | · | · | · | · | RCWSXQ +pii | RQ | · | · | · | · | RPQ |
| Tax Template | R | R | R | R | · | · | · | · | RCWD | R | · | · | · | · | RQ |
| Item Tax Template | R | R | R | R | RCWQ | R | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Tax Category | R | R | R | R | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Tax Withholding Category | R | R | R | R | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |

### Assets

| Document type | SM | SU | PM | PU | StM | StU | MfM | MfU | AM | AU | CoS | CSA | CST | CR | VW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Asset (doc) | · | · | · | · | · | · | · | · | RCWSXQ | RCWSQ | · | · | · | · | RPQ |
| Asset Category | · | · | · | · | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Asset Maintenance | · | · | · | · | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |
| Location | · | · | · | · | · | · | · | · | RCWDQ | RQ | · | · | · | · | RQ |

### Secretarial

| Document type | SM | SU | PM | PU | StM | StU | MfM | MfU | AM | AU | CoS | CSA | CST | CR | VW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Secretarial Approval (doc) | · | · | · | · | · | · | · | · | RWSQ | · | RWSQ | RWQ | RQ | RWSQ | · |
| Secretarial Auditor (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ +pii+rst | RCWPQ | RQ | RQ | · |
| Secretarial Beneficial Owner (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ +pii+rst | RCWPQ | RQ | RQ | · |
| Secretarial Capital Event (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Secretarial Certified True Copy (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ +pii+rst | RCWPQ | RQ | RQ | · |
| Secretarial Charge (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Secretarial Circular Resolution (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Secretarial Committee (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Secretarial Compliance Item (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RWSQ | · |
| Secretarial Compliance Rule (doc) | · | · | · | · | · | · | · | · | · | · | RQ | RQ | RQ | RWSQ | · |
| Secretarial DSC (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ +pii+rst | RCWPQ | RQ | RQ | · |
| Secretarial Document (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RWSQ | · |
| Secretarial Entity (doc) | · | · | · | · | · | · | · | · | RQ +pii | · | RCWDSXPEQ +pii+rst | RCWPQ | RQ | RQ | · |
| Secretarial Filing (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Secretarial Financial Facts (doc) | · | · | · | · | · | · | · | · | RCWDSXPEQ | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Secretarial Group Link (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Secretarial Meeting (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ +pii+rst | RCWPQ | RQ | RQ | · |
| Secretarial Member (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ +pii+rst | RCWPQ | RQ | RQ | · |
| Secretarial Person (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ +pii+rst | RCWPQ | RQ | RQ | · |
| Secretarial Related Party (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Secretarial Share Certificate (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Secretarial Share Transfer (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Secretarial Task (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Secretarial s.186 Entry (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Engagement (doc) | · | · | · | · | · | · | · | · | RCWDSXPEQ | · | RQ | · | · | · | · |
| Engagement Invitation (doc) | · | · | · | · | · | · | · | · | RCWDSXPEQ | · | RCWDSXPEQ | RQ | · | · | · |

### Data Migration

| Document type | SM | SU | PM | PU | StM | StU | MfM | MfU | AM | AU | CoS | CSA | CST | CR | VW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Data Migration (doc) | RQ | · | RQ | · | RQ | · | · | · | RCWSXPEQ | RQ | · | · | · | · | · |

### Practice

| Document type | SM | SU | PM | PU | StM | StU | MfM | MfU | AM | AU | CoS | CSA | CST | CR | VW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Practice Client | · | · | · | · | · | · | · | · | RWQ +pii | RQ | RWQ +pii | · | · | · | · |

### Setup

| Document type | SM | SU | PM | PU | StM | StU | MfM | MfU | AM | AU | CoS | CSA | CST | CR | VW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Company | R +pii | R | R | R | R | R | R | R | R +pii | R | R +pii | R | R | R | R |
| Currency | · | · | · | · | · | · | · | · | R | R | · | · | · | · | R |
| Address | RCWDQ +pii | RCWQ | R | R | R | R | · | · | R +pii | R | · | · | · | · | R |
| Contact | RCWDQ +pii | RCWQ | R | R | R | R | · | · | R +pii | R | · | · | · | · | R |
| Attachment (doc) | · | · | · | · | · | · | · | · | · | · | RCWDSXPEQLO | RCWPQL | RQ | RQ | · |
| Document Capture | RCWD +pii | RCW | RCWD | RCW | · | · | · | · | RCWD +pii | RCW | · | · | · | · | · |

## 3. Practice roles × document types

Action codes: **R** read, **C** create, **W** write, **D** delete, **S** submit, **X** cancel, **P** print, **E** email, **Q** report, **L** download, **O** export. **+pii** sees personal fields unmasked (PAN, phone, bank details); **+rst** sees restricted fields (KYC tier). **·** no access. Owner (System Manager) and a practice Partner hold every action on every document type and are not shown.

Column keys: **PrM** Practice Manager, **PrS** Practice Staff, **PrA** Practice Article.

### Sales

| Document type | PrM | PrS | PrA |
|---|---|---|---|

### Purchase

| Document type | PrM | PrS | PrA |
|---|---|---|---|

### Inventory

| Document type | PrM | PrS | PrA |
|---|---|---|---|

### Manufacturing

| Document type | PrM | PrS | PrA |
|---|---|---|---|

### Accounts

| Document type | PrM | PrS | PrA |
|---|---|---|---|

### Taxation

| Document type | PrM | PrS | PrA |
|---|---|---|---|

### Assets

| Document type | PrM | PrS | PrA |
|---|---|---|---|

### Secretarial

| Document type | PrM | PrS | PrA |
|---|---|---|---|

### Data Migration

| Document type | PrM | PrS | PrA |
|---|---|---|---|

### Practice

| Document type | PrM | PrS | PrA |
|---|---|---|---|
| Practice Client | RWQ +pii | RWQ | RWQ |
| All Practice Clients | R | · | · |
| Client Assignment | RW | · | · |

### Setup

| Document type | PrM | PrS | PrA |
|---|---|---|---|
| Company | R +pii | R | R |

## 4. Projected and delegated roles × document types

What a firm person can do *inside a client's books*: managed clients through Practice Accountant / Preparer / Viewer (by the person's level on that client), connected businesses through the Delegated roles the business consented to. Action codes: **R** read, **C** create, **W** write, **D** delete, **S** submit, **X** cancel, **P** print, **E** email, **Q** report, **L** download, **O** export. **+pii** sees personal fields unmasked (PAN, phone, bank details); **+rst** sees restricted fields (KYC tier). **·** no access. Owner (System Manager) and a practice Partner hold every action on every document type and are not shown.

Column keys: **PAc** Practice Accountant, **PPr** Practice Preparer, **PVw** Practice Viewer, **DBk** Delegated CA Bookkeeping, **DPr** Delegated CA Preparer, **DGST** Delegated GST Returns, **DTDS** Delegated TDS Returns, **DIT** Delegated Income Tax, **DCS** Delegated CS Secretarial, **DObs** Delegated CS Observer, **DFct** Delegated CS Facts, **DRep** Delegated CS Reports, **DLed** Delegated CS Ledger, **DBnk** Delegated CS Banking.

### Sales

| Document type | PAc | PPr | PVw | DBk | DPr | DGST | DTDS | DIT | DCS | DObs | DFct | DRep | DLed | DBnk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Quotation (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Sales Order (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Customer | RCWDQ +pii | RCWQ +pii | RQ | RCWQ +pii | RCWQ +pii | · | · | · | · | · | · | · | · | · |
| Customer Group | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Territory | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Sales Person | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Sales Partner | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Campaign | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Business Contact | RCWD +pii | RCW +pii | R | RCW +pii | RCW +pii | · | · | · | · | · | · | · | · | · |
| UTM Source | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Coupon Code | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Pricing Rule | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Promotional Scheme | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Shipping Rule | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Contribution Margin Plan (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Blanket Order | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Monthly Distribution | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |

### Purchase

| Document type | PAc | PPr | PVw | DBk | DPr | DGST | DTDS | DIT | DCS | DObs | DFct | DRep | DLed | DBnk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Material Request (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Request for Quotation (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Supplier Quotation (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Purchase Order (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Supplier | RCWDQ +pii | RCWQ +pii | RQ | RCWQ +pii | RCWQ +pii | · | · | · | · | · | · | · | · | · |
| Supplier Group | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |

### Inventory

| Document type | PAc | PPr | PVw | DBk | DPr | DGST | DTDS | DIT | DCS | DObs | DFct | DRep | DLed | DBnk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Item | RCWQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Item Group | RCW | RCW | R | RCW | RCW | · | · | · | · | · | · | · | · | · |
| Item Price | RCW | RCW | R | RCW | RCW | · | · | · | · | · | · | · | · | · |
| Price List | RCW | RCW | R | RCW | RCW | · | · | · | · | · | · | · | · | · |
| Item Alternative | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Product Bundle | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Warehouse | RCW | RCW | R | RCW | RCW | · | · | · | · | · | · | · | · | · |
| UOM | RCW | RCW | R | RCW | RCW | · | · | · | · | · | · | · | · | · |
| Batch | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Serial No | RQ | RQ | RQ | RQ | RQ | · | · | · | · | · | · | · | · | · |
| Service Credit | RCWQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Stock Entry (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Stock Reconciliation (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Stock Ledger Entry | RQ | RQ | RQ | RQ | RQ | · | · | · | · | · | · | · | · | · |
| Delivery Note (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Purchase Receipt (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |

### Manufacturing

| Document type | PAc | PPr | PVw | DBk | DPr | DGST | DTDS | DIT | DCS | DObs | DFct | DRep | DLed | DBnk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

### Accounts

| Document type | PAc | PPr | PVw | DBk | DPr | DGST | DTDS | DIT | DCS | DObs | DFct | DRep | DLed | DBnk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Sales Invoice (doc) | RCWDSXPEQ +pii | RCWPEQ +pii | RPQ | RCWSXPEQ +pii | RCWPEQ +pii | · | · | · | · | · | · | · | RQ | · |
| Purchase Invoice (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | RQ | · |
| Journal Entry (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | RQ | · |
| Payment Entry (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | RQ |
| Payment Request (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Period Closing Voucher (doc) | RCS | RC | R | RCS | RC | · | · | · | · | · | · | · | · | · |
| GL Entry (doc) | RQ | RQ | RQ | RCWSQ | RQ | · | · | · | · | · | · | · | RQ | · |
| Account | RCWQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | RQ | · | · |
| Cost Center | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | RQ | · | · |
| Fiscal Year | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | RQ | · | · |
| Budget (doc) | RCWSXQ | RCWQ | RQ | RCWSXQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Bank | RCWDQ +pii | RCWQ +pii | RQ | RCWQ +pii | RCWQ +pii | · | · | · | · | · | · | · | · | · |
| Bank Account | RCWDQ +pii | RCWQ +pii | RQ | RCWQ +pii | RCWQ +pii | · | · | · | · | · | · | · | · | RQ |
| Bank Transaction | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | RQ |
| Mode of Payment | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Payment Terms Template | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Terms Template | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Dunning Type | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Subscription | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Subscription Plan | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Recurring Commitment | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Currency Exchange | RCW | RCW | R | RCW | RCW | · | · | · | · | · | · | · | · | · |
| Share Transfer (doc) | RCWSXQ | RCWQ | RQ | RCWSXQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Share Type | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Shareholder | RCWDQ +pii | RCWQ +pii | RQ | RCWQ +pii | RCWQ +pii | · | · | · | · | · | · | · | · | · |

### Taxation

| Document type | PAc | PPr | PVw | DBk | DPr | DGST | DTDS | DIT | DCS | DObs | DFct | DRep | DLed | DBnk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| GST Return (doc) | RCWSQ | RCWQ | RQ | · | · | RQ | · | · | · | · | · | · | · | · |
| TDS Return (doc) | RCWSQ +pii | RCWQ +pii | RQ | · | · | · | RQ | · | · | · | · | · | · | · |
| Income Tax Computation (doc) | RCWSXQ +pii | RCWQ +pii | RQ | · | · | · | · | RCWSQ | · | · | · | · | · | · |
| Tax Template | RCWD | RCW | R | RCW | RCW | · | · | · | · | · | · | · | · | · |
| Item Tax Template | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Tax Category | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Tax Withholding Category | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |

### Assets

| Document type | PAc | PPr | PVw | DBk | DPr | DGST | DTDS | DIT | DCS | DObs | DFct | DRep | DLed | DBnk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Asset (doc) | RCWSXQ | RCWQ | RQ | RCWSXQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Asset Category | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Asset Maintenance | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |
| Location | RCWDQ | RCWQ | RQ | RCWQ | RCWQ | · | · | · | · | · | · | · | · | · |

### Secretarial

| Document type | PAc | PPr | PVw | DBk | DPr | DGST | DTDS | DIT | DCS | DObs | DFct | DRep | DLed | DBnk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Secretarial Approval (doc) | RWSQ | RWQ | RQ | RWSQ | RWQ | · | · | · | · | · | · | · | · | · |
| Secretarial Auditor (doc) | · | · | · | · | · | · | · | · | RCWPQ +pii+rst | RQ | · | · | · | · |
| Secretarial Beneficial Owner (doc) | · | · | · | · | · | · | · | · | RCWPQ +pii+rst | RQ | · | · | · | · |
| Secretarial Capital Event (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial Certified True Copy (doc) | · | · | · | · | · | · | · | · | RCWPQ +pii+rst | RQ | · | · | · | · |
| Secretarial Charge (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial Circular Resolution (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial Committee (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial Compliance Item (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial Compliance Rule (doc) | · | · | · | · | · | · | · | · | RQ | RQ | · | · | · | · |
| Secretarial DSC (doc) | · | · | · | · | · | · | · | · | RCWPQ +pii+rst | RQ | · | · | · | · |
| Secretarial Document (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial Entity (doc) | RQ +pii | RQ +pii | RQ | RQ +pii | RQ +pii | · | · | · | RCWPQ +pii+rst | RQ | · | · | · | · |
| Secretarial Filing (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial Financial Facts (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | RQ | RQ | RQ | · |
| Secretarial Group Link (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial Meeting (doc) | · | · | · | · | · | · | · | · | RCWPQ +pii+rst | RQ | · | · | · | · |
| Secretarial Member (doc) | · | · | · | · | · | · | · | · | RCWPQ +pii+rst | RQ | · | · | · | · |
| Secretarial Person (doc) | · | · | · | · | · | · | · | · | RCWPQ +pii+rst | RQ | · | · | · | · |
| Secretarial Related Party (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial Share Certificate (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial Share Transfer (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial Task (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Secretarial s.186 Entry (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Engagement (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |
| Engagement Invitation (doc) | RCWDSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |

### Data Migration

| Document type | PAc | PPr | PVw | DBk | DPr | DGST | DTDS | DIT | DCS | DObs | DFct | DRep | DLed | DBnk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Data Migration (doc) | RCWSXPEQ | RCWPEQ | RPQ | RCWSXPEQ | RCWPEQ | · | · | · | · | · | · | · | · | · |

### Practice

| Document type | PAc | PPr | PVw | DBk | DPr | DGST | DTDS | DIT | DCS | DObs | DFct | DRep | DLed | DBnk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Practice Client | RWQ +pii | RWQ +pii | RQ | RWQ +pii | RWQ +pii | · | · | · | · | · | · | · | · | · |

### Setup

| Document type | PAc | PPr | PVw | DBk | DPr | DGST | DTDS | DIT | DCS | DObs | DFct | DRep | DLed | DBnk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Company | R +pii | R +pii | R | R +pii | R +pii | · | · | · | · | · | · | · | · | · |
| Currency | R | R | R | R | R | · | · | · | · | · | · | · | · | · |
| Address | RCWDQ +pii | RCWQ +pii | RQ | RCWQ +pii | RCWQ +pii | · | · | · | · | · | · | · | · | · |
| Contact | RCWDQ +pii | RCWQ +pii | RQ | RCWQ +pii | RCWQ +pii | · | · | · | · | · | · | · | · | · |
| Attachment (doc) | · | · | · | · | · | · | · | · | RCWPQ | RQ | · | · | · | · |
| Document Capture | RCWD +pii | RCW +pii | R | RCW +pii | RCW +pii | · | · | · | · | · | · | · | · | · |
