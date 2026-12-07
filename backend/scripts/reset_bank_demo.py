"""Put Mango Appliances Demo's bank statements back as seeded, after a demo of
docs/PAYMENTS_AND_BANK_RECONCILIATION_DEMO_GUIDE.md.

Works through the running API, so it obeys the same rules as the screens:
  1. every matched line on every bank account is unmatched (vouchers the
     reconciliation screen created are cancelled, payments already in the
     books are only un-cleared);
  2. every imported statement is deleted, with its lines;
  3. lines added one at a time with no statement are deleted too.
The 12 HDFC lines the seed made (no statement) are kept, unmatched.

What it cannot undo: payments entered on the Payment Entry form, cancellations,
advances set against invoices. See the guide's section 5.

    cd backend
    python -m scripts.reset_bank_demo                        # local stack, port 8000
    python -m scripts.reset_bank_demo --base http://127.0.0.1:8000 --email manager@demo-erp.com

In Docker: docker exec optierp-mig-backend-1 python -m scripts.reset_bank_demo
"""

from __future__ import annotations

import argparse
import sys

import httpx

SEEDED = {f"ACC-BTN-2026-{i:05d}" for i in range(1, 13)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8000", help="backend URL (default %(default)s)")
    ap.add_argument("--email", default="manager@demo-erp.com", help="an Accounts Manager of the demo company")
    ap.add_argument("--password", default="Demo!Pass123")
    args = ap.parse_args()

    c = httpx.Client(base_url=args.base.rstrip("/") + "/api/v1", timeout=60)
    r = c.post("/auth/login", json={"email": args.email, "password": args.password})
    if r.status_code != 200:
        print(f"Sign-in failed ({r.status_code}): {r.text[:200]}")
        return 1
    c.headers["Authorization"] = "Bearer " + r.json()["access_token"]

    accounts = c.get("/bank-accounts", params={"page_size": 200})
    if accounts.status_code != 200:  # the bank account list lives in the generic registry
        accounts = c.get("/registry/bank-account", params={"page_size": 200})
    accounts.raise_for_status()
    for ba in accounts.json()["items"]:
        name = ba.get("account_name") or ba.get("name")

        def lines() -> list[dict]:
            resp = c.get("/bank-transactions", params={"bank_account_id": ba["id"], "page_size": 500})
            resp.raise_for_status()
            return resp.json()["items"]

        unmatched = 0
        # a pair (returned cheque) is undone from either side, so re-read after each
        while True:
            matched = [t for t in lines() if t.get("matches")]
            if not matched:
                break
            resp = c.post(f"/bank-transactions/{matched[0]['id']}/unreconcile")
            if resp.status_code >= 300:
                print(f"  {name}: could not unmatch {matched[0]['name']}: {resp.text[:200]}")
                return 1
            unmatched += 1

        statements = c.get("/bank-statements", params={"bank_account_id": ba["id"]})
        statements.raise_for_status()
        for s in statements.json():
            resp = c.delete(f"/bank-statements/{s['id']}")
            if resp.status_code >= 300:
                print(f"  {name}: could not delete statement {s.get('file_name')}: {resp.text[:200]}")
                return 1

        loose = [t for t in lines() if t["name"] not in SEEDED]
        for t in loose:
            c.delete(f"/bank-transactions/{t['id']}").raise_for_status()

        left = lines()
        print(f"{name}: {unmatched} line(s) unmatched, {len(statements.json())} statement(s) and "
              f"{len(loose)} loose line(s) deleted; {len(left)} seeded line(s) left")
    return 0


if __name__ == "__main__":
    sys.exit(main())
