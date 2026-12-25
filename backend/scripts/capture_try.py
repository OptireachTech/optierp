"""Upload one photo or PDF to /captures and print what was read.

    python -m scripts.capture_try card.jpg --email manager@demo-erp.com --password "Demo!Pass123"
    python -m scripts.capture_try bill.pdf --kind purchase_invoice ...
    python -m scripts.capture_try card.jpg --save-as business_contact     # also confirms the save

Nothing is saved unless you pass --save-as (cards) or --approve (invoices).
"""
from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import sys
import time
import uuid
from pathlib import Path

import httpx


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("file")
    p.add_argument("--kind", default="card", choices=["card", "purchase_invoice", "sales_invoice"])
    p.add_argument("--base", default="http://127.0.0.1:8000/api/v1")
    p.add_argument("--email", required=True)
    p.add_argument("--password", required=True)
    p.add_argument("--save-as", choices=["customer_contact", "supplier_contact", "lead", "business_contact"])
    p.add_argument("--approve", action="store_true")
    a = p.parse_args()

    path = Path(a.file)
    ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    with httpx.Client(base_url=a.base, timeout=120) as c:
        r = c.post("/auth/login", json={"email": a.email, "password": a.password})
        r.raise_for_status()
        c.headers["Authorization"] = "Bearer " + r.json()["access_token"]

        r = c.post("/captures", json={"kind": a.kind, "file_name": path.name, "content_type": ctype,
                                      "content_base64": base64.b64encode(path.read_bytes()).decode()})
        if r.status_code != 201:
            print(r.status_code, r.text[:500])
            return 1
        cid = r.json()["id"]
        print("uploaded", cid)
        for _ in range(60):
            time.sleep(2)
            cap = c.get(f"/captures/{cid}").json()
            if cap["status"] not in ("uploaded", "processing"):
                break
        print("status:", cap["status"], "| provider:", cap.get("provider"), "| error:", cap.get("error"))
        for name, f in (cap.get("fields") or {}).items():
            flag = "  <-- check" if f.get("uncertain") else ""
            print(f"  {name:14} {f.get('value')!r}  ({f.get('confidence')}){flag}")
        for i, ln in enumerate(cap.get("lines") or []):
            print("  line", i, json.dumps(ln, default=str)[:200])
        if cap.get("review"):
            print("review:", json.dumps(cap["review"], default=str)[:700])

        key = {"Idempotency-Key": str(uuid.uuid4())}
        if a.save_as and a.kind == "card":
            r = c.post(f"/captures/{cid}/save-contact", headers=key, json={"save_as": a.save_as})
            print("save-contact", r.status_code, r.text[:400])
        if a.approve and a.kind != "card":
            r = c.post(f"/captures/{cid}/validate")
            print("validate", r.status_code, r.text[:600])
            r = c.post(f"/captures/{cid}/approve", headers=key, json={})
            print("approve", r.status_code, r.text[:400])
    return 0


if __name__ == "__main__":
    sys.exit(main())
