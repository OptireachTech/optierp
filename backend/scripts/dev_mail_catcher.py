"""A local mail catcher for testing and demos: no Docker, no dependencies.

    cd backend && python -m scripts.dev_mail_catcher

* SMTP on 127.0.0.1:1025 accepts every message (no TLS, no auth). The backend needs
  ``SMTP_HOST=127.0.0.1``, ``SMTP_PORT=1025`` and ``SMTP_TLS=false`` (see
  docs/ADVISOR_CONSENT_DEMO_GUIDE.md).
* A web inbox on http://127.0.0.1:8025 lists messages, newest first, refreshing every
  few seconds. Each message shows its HTML and plain-text parts, and its links can be
  clicked, so a consent link opens straight in the app.
* Messages are kept as .eml files in the system temp folder (``optierp-dev-mail``), or
  in ``--dir``. "Clear all" empties it.

It is the same idea as MailHog (docker-compose's ``mailhog`` service), on the same ports,
so run one or the other, not both. Development only: it never sends anything anywhere.
"""

from __future__ import annotations

import argparse
import asyncio
import email
import html
import re
import tempfile
from datetime import datetime
from email import policy
from pathlib import Path

LINK = re.compile(r"https?://[^\s<>\"')]+")


class Store:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def files(self) -> list[Path]:
        return sorted(self.folder.glob("*.eml"), reverse=True)

    def save(self, data: bytes) -> None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        (self.folder / f"{stamp}.eml").write_bytes(data)

    def clear(self) -> None:
        for f in self.files():
            f.unlink(missing_ok=True)


# --- SMTP -----------------------------------------------------------------------------------


def smtp_handler(store: Store):
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        def send(line: str) -> None:
            writer.write((line + "\r\n").encode())

        send("220 optierp-dev-mail ready")
        await writer.drain()
        while True:
            raw = await reader.readline()
            if not raw:
                break
            verb = raw.decode(errors="replace").strip().split(" ", 1)[0].upper()
            if verb in ("EHLO", "HELO"):
                send("250-optierp-dev-mail")
                send("250 8BITMIME")
            elif verb == "DATA":
                send("354 end with <CRLF>.<CRLF>")
                await writer.drain()
                lines = []
                while True:
                    line = await reader.readline()
                    if line in (b".\r\n", b".\n", b""):
                        break
                    lines.append(line[1:] if line.startswith(b"..") else line)
                store.save(b"".join(lines))
                send("250 queued")
            elif verb == "QUIT":
                send("221 bye")
                await writer.drain()
                break
            else:
                send("250 OK")
            await writer.drain()
        writer.close()

    return handle


# --- web inbox ------------------------------------------------------------------------------


def _parse(path: Path):
    return email.message_from_bytes(path.read_bytes(), policy=policy.default)


def _page(title: str, body: str, refresh: bool = False) -> str:
    meta = '<meta http-equiv="refresh" content="4">' if refresh else ""
    return f"""<!doctype html><html><head><meta charset="utf-8">{meta}<title>{html.escape(title)}</title>
<style>
body{{font-family:Arial,sans-serif;margin:0;background:#f9fafb;color:#1f2937}}
header{{background:#1d4ed8;color:#fff;padding:12px 20px;display:flex;justify-content:space-between;align-items:center}}
header a{{color:#fff}} main{{padding:20px;max-width:1100px;margin:auto}}
table{{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e5e7eb}}
td,th{{padding:8px 10px;border-bottom:1px solid #f3f4f6;text-align:left;font-size:14px;vertical-align:top}}
th{{background:#f3f4f6;font-size:12px;text-transform:uppercase;color:#6b7280}}
a{{color:#1d4ed8}} .btn{{display:inline-block;background:#1d4ed8;color:#fff;padding:4px 10px;border-radius:4px;
text-decoration:none;font-size:12px;margin:2px 4px 2px 0}} pre{{white-space:pre-wrap;background:#fff;border:1px solid #e5e7eb;padding:12px}}
iframe{{width:100%;height:520px;border:1px solid #e5e7eb;background:#fff}} .muted{{color:#6b7280;font-size:12px}}
</style></head><body><header><b>OptiERP dev mail</b><span><a href="/">Inbox</a> &nbsp; <a href="/clear"
onclick="return confirm('Delete every message?')">Clear all</a></span></header><main>{body}</main></body></html>"""


def _links(text: str) -> list[str]:
    return [u.rstrip(".,") for u in LINK.findall(text or "")]


def _app_links(text: str) -> str:
    out = []
    for url in _links(text):
        if "/consent#t=" in url:
            out.append(f'<a class="btn" href="{html.escape(url)}" target="_blank">Open consent link</a>')
        elif "/practice-invite#t=" in url:
            out.append(f'<a class="btn" href="{html.escape(url)}" target="_blank">Open invitation link</a>')
    return "".join(out)


def _inbox(store: Store) -> str:
    rows = []
    for f in store.files():
        msg = _parse(f)
        body = msg.get_body(preferencelist=("plain", "html"))
        text = body.get_content() if body else ""
        when = datetime.strptime(f.stem[:15], "%Y%m%d-%H%M%S").strftime("%d %b %H:%M:%S")
        rows.append(
            f'<tr><td class="muted">{when}</td><td>{html.escape(str(msg["To"]))}</td>'
            f'<td><a href="/m/{f.stem}">{html.escape(str(msg["Subject"]))}</a><br>{_app_links(text)}</td></tr>'
        )
    table = ("<table><tr><th>Received</th><th>To</th><th>Subject</th></tr>" + "".join(rows) + "</table>"
             if rows else '<p class="muted">No mail yet. Messages sent by the backend appear here.</p>')
    return _page("Dev mail", table, refresh=True)


def _message(store: Store, stem: str) -> str | None:
    path = store.folder / f"{stem}.eml"
    if not re.fullmatch(r"[0-9\-]+", stem) or not path.exists():
        return None
    msg = _parse(path)
    plain = msg.get_body(preferencelist=("plain",))
    rich = msg.get_body(preferencelist=("html",))
    text = plain.get_content() if plain else ""
    attachments = [p.get_filename() for p in msg.iter_attachments() if p.get_filename()]
    linked = LINK.sub(lambda m: f'<a href="{html.escape(m.group(0))}" target="_blank">{html.escape(m.group(0))}</a>',
                      html.escape(text))
    body = (f"<h2>{html.escape(str(msg['Subject']))}</h2>"
            f'<p class="muted">From {html.escape(str(msg["From"]))} to {html.escape(str(msg["To"]))}</p>'
            f"<p>{_app_links(text)}</p>"
            + (f'<p class="muted">Attachments: {html.escape(", ".join(attachments))}</p>' if attachments else "")
            + (f'<h3>HTML</h3><iframe sandbox="allow-popups allow-popups-to-escape-sandbox" '
               f'srcdoc="{html.escape(rich.get_content(), quote=True)}"></iframe>' if rich else "")
            + f"<h3>Plain text</h3><pre>{linked}</pre>"
            + f'<p><a href="/m/{stem}.eml">Download .eml</a></p>')
    return _page(str(msg["Subject"]), body)


def web_handler(store: Store):
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request = await reader.readline()
            while (await reader.readline()) not in (b"\r\n", b"\n", b""):
                pass
            parts = request.decode(errors="replace").split(" ")
            path = parts[1] if len(parts) > 1 else "/"
            status, ctype, payload = "200 OK", "text/html; charset=utf-8", b""
            if path == "/":
                payload = _inbox(store).encode()
            elif path == "/clear":
                store.clear()
                status, payload = "303 See Other", b""
            elif path.startswith("/m/") and path.endswith(".eml"):
                f = store.folder / f"{path[3:-4]}.eml"
                if re.fullmatch(r"[0-9\-]+", path[3:-4]) and f.exists():
                    ctype, payload = "message/rfc822", f.read_bytes()
                else:
                    status, payload = "404 Not Found", b"Not found"
            elif path.startswith("/m/"):
                page = _message(store, path[3:])
                status, payload = ("200 OK", page.encode()) if page else ("404 Not Found", b"Not found")
            else:
                status, payload = "404 Not Found", b"Not found"
            head = f"HTTP/1.1 {status}\r\nContent-Type: {ctype}\r\nContent-Length: {len(payload)}\r\nConnection: close\r\n"
            if status.startswith("303"):
                head += "Location: /\r\n"
            writer.write(head.encode() + b"\r\n" + payload)
            await writer.drain()
        finally:
            writer.close()

    return handle


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--smtp-port", type=int, default=1025)
    parser.add_argument("--web-port", type=int, default=8025)
    parser.add_argument("--dir", default=str(Path(tempfile.gettempdir()) / "optierp-dev-mail"))
    args = parser.parse_args()
    store = Store(Path(args.dir))
    smtp = await asyncio.start_server(smtp_handler(store), "127.0.0.1", args.smtp_port)
    web = await asyncio.start_server(web_handler(store), "127.0.0.1", args.web_port)
    print(f"SMTP   127.0.0.1:{args.smtp_port}\nInbox  http://127.0.0.1:{args.web_port}\nFolder {store.folder}", flush=True)
    async with smtp, web:
        await asyncio.gather(smtp.serve_forever(), web.serve_forever())


if __name__ == "__main__":
    asyncio.run(main())
