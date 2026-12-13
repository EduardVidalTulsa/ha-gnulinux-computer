#!/usr/bin/env python3
"""Anonymous usage counter for the GNU+Linux Computer integration.

Receives opt-in pings (random id, version and, at the "distro" level, distribution /
package manager / architecture), keeps one row per id and publishes aggregate counts.
It never stores IP addresses (nginx does not log them either) or anything else.
"""

import json
import re
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = "/var/lib/glc-stats/stats.db"
ACTIVE_DAYS = 30
EXPIRE_DAYS = 90
MAX_BODY = 1024
PMS = {"pacman", "aur", "dnf", "ostree", "zypper", "apt", "apk", "flatpak", "snap", "firmware"}
FAMILY = {"pacman": "Arch", "apt": "Debian", "dnf": "Red Hat", "ostree": "Red Hat", "zypper": "SUSE", "apk": "Alpine"}
EXTRAS = {"aur": "AUR", "flatpak": "Flatpak", "snap": "Snap", "firmware": "Firmware (fwupd)"}
ID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
VER_RE = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}$")
OS_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,31}$")
ARCH_RE = re.compile(r"^[a-z0-9_]{1,16}$")

db = sqlite3.connect(DB, check_same_thread=False, isolation_level=None)
db.execute(
    "CREATE TABLE IF NOT EXISTS machines (id TEXT PRIMARY KEY, first_seen INT, last_seen INT,"
    " ver TEXT, level TEXT, os_id TEXT, pm TEXT, arch TEXT)"
)


def parse(body: bytes):
    d = json.loads(body)
    if not isinstance(d, dict) or not ID_RE.match(str(d.get("id", ""))):
        raise ValueError("id")
    if not VER_RE.match(str(d.get("ver", ""))):
        raise ValueError("ver")
    level = d.get("level")
    if level not in ("basic", "distro"):
        raise ValueError("level")
    os_id = pm = arch = None
    if level == "distro":
        os_id, arch = str(d.get("os", "")), str(d.get("arch", ""))
        if not OS_RE.match(os_id) or not ARCH_RE.match(arch):
            raise ValueError("os/arch")
        pms = d.get("pm", [])
        if not isinstance(pms, list) or not set(pms) <= PMS:
            raise ValueError("pm")
        pm = ",".join(sorted(set(pms)))
    return d["id"], d["ver"], level, os_id, pm, arch


def stats() -> dict:
    now = int(time.time())
    db.execute("DELETE FROM machines WHERE last_seen < ?", (now - EXPIRE_DAYS * 86400,))
    rows = db.execute(
        "SELECT ver, level, os_id, pm, arch FROM machines WHERE last_seen >= ?",
        (now - ACTIVE_DAYS * 86400,),
    ).fetchall()
    out = {"computers": len(rows), "active_days": ACTIVE_DAYS, "versions": {}, "distros": {},
           "package_managers": {}, "families": {}, "extras": {}, "architectures": {},
           "reporting_distro": 0}
    for ver, level, os_id, pm, arch in rows:
        out["versions"][ver] = out["versions"].get(ver, 0) + 1
        if level == "distro":
            out["reporting_distro"] += 1
            out["distros"][os_id] = out["distros"].get(os_id, 0) + 1
            out["architectures"][arch] = out["architectures"].get(arch, 0) + 1
            pms = [p for p in (pm or "").split(",") if p]
            for p in pms:
                out["package_managers"][p] = out["package_managers"].get(p, 0) + 1
            for fam in {FAMILY[p] for p in pms if p in FAMILY}:  # once per computer
                out["families"][fam] = out["families"].get(fam, 0) + 1
            for p in pms:
                if p in EXTRAS:
                    out["extras"][EXTRAS[p]] = out["extras"].get(EXTRAS[p], 0) + 1
    for k in ("versions", "distros", "package_managers", "families", "extras", "architectures"):
        out[k] = dict(sorted(out[k].items(), key=lambda kv: -kv[1]))
    return out


def page(s: dict) -> str:
    def table(title, d):
        rows = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in d.items()) or "<tr><td colspan=2>no data yet</td></tr>"
        return f"<h2>{title}</h2><table>{rows}</table>"

    return (
        "<!doctype html><meta charset=utf-8><title>GNU+Linux Computer: installed computers</title>"
        "<style>body{font:16px system-ui;max-width:640px;margin:2em auto;padding:0 1em}"
        "td{padding:2px 14px 2px 0}</style>"
        f"<h1>{s['computers']} computers</h1>"
        f"<p>Active in the last {s['active_days']} days, counted from anonymous opt-in reports "
        f"({s['reporting_distro']} of them share their distribution). Computers whose owners "
        "left telemetry off are not counted, so the real number is higher.</p>"
        + table("Family (by its base package manager)", s["families"])
        + table("Distribution", s["distros"])
        + table("Also installed (extra sources, on top of the family's own: a computer can have several)", s["extras"])
        + table("Architecture", s["architectures"])
        + table("Integration version", s["versions"])
        + '<p><a href="https://github.com/EduardVidalTulsa/ha-gnulinux-computer">ha-gnulinux-computer</a></p>'
    )


class Handler(BaseHTTPRequestHandler):
    server_version = "glc-stats"

    def log_message(self, *args):  # no access log: no IPs on disk
        pass

    def _send(self, code, body=b"", ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=300")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        s = stats()
        if self.path == "/v1/stats.json":
            self._send(200, json.dumps(s).encode())
        elif self.path == "/v1/badge/computers.json":
            self._send(200, json.dumps({"schemaVersion": 1, "label": "computers reporting", "message": str(s["computers"]), "color": "blue"}).encode())
        elif self.path in ("/", "/index.html"):
            self._send(200, page(s).encode(), "text/html; charset=utf-8")
        else:
            self._send(404)

    def do_POST(self):
        if self.path != "/v1/ping":
            return self._send(404)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= MAX_BODY:
                raise ValueError("size")
            id_, ver, level, os_id, pm, arch = parse(self.rfile.read(n))
        except (ValueError, json.JSONDecodeError):
            return self._send(400)
        now = int(time.time())
        db.execute(
            "INSERT INTO machines (id, first_seen, last_seen, ver, level, os_id, pm, arch)"
            " VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET last_seen=?, ver=?, level=?,"
            " os_id=?, pm=?, arch=?",
            (id_, now, now, ver, level, os_id, pm, arch, now, ver, level, os_id, pm, arch),
        )
        self._send(204)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8099), Handler).serve_forever()
