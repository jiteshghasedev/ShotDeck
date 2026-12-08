#!/usr/bin/env python3
"""Time each layer between this machine and ShotGrid. Read-only.

Run the same command on a Linux and a Windows workstation and compare:

    python tools/sg_latency.py [project] [rounds]

Network (DNS, TCP, TLS), connection setup (Shotgun() and its first call,
which is what each new Flow worker thread pays), and the task-page calls
Flow makes (find + summarize), cold and on a reused connection.
Prints min / median / max in milliseconds.
"""

import os
import platform
import socket
import ssl
import statistics
import sys
import time
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
import shotgun_api3  # noqa: E402

PROJECT = sys.argv[1] if len(sys.argv) > 1 else None
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 5
HOST = urlparse(config.SG_SITE).hostname
FIELDS = ["content", "sg_status_list", "entity", "step", "project",
          config.TASK_OWNER_FIELD, "due_date", "updated_at"]


def timed(name, fn, rounds=ROUNDS):
    ms = []
    for _ in range(rounds):
        t = time.perf_counter()
        fn()
        ms.append((time.perf_counter() - t) * 1000)
    print(f"{name:<34} min {min(ms):8.1f}  med {statistics.median(ms):8.1f}"
          f"  max {max(ms):8.1f}")


def tcp():
    socket.create_connection((HOST, 443), timeout=10).close()


def tls():
    raw = socket.create_connection((HOST, 443), timeout=10)
    ssl.create_default_context().wrap_socket(raw, server_hostname=HOST).close()


def new_sg():
    return shotgun_api3.Shotgun(config.SG_SITE, script_name=config.SG_SCRIPT_NAME,
                                api_key=config.SG_SCRIPT_KEY)


def main():
    print(f"{platform.system()} {platform.release()}  python {platform.python_version()}"
          f"  shotgun_api3 {shotgun_api3.__version__}  host {socket.gethostname()}")
    print("proxy env:", {k: v for k, v in os.environ.items()
                         if "proxy" in k.lower()} or "none")
    for fam, *_, addr in socket.getaddrinfo(HOST, 443, proto=socket.IPPROTO_TCP):
        print("resolves to", fam.name, addr[0])
    print()

    timed("DNS lookup", lambda: socket.getaddrinfo(HOST, 443))
    timed("TCP connect", tcp)
    timed("TCP + TLS handshake", tls)
    timed("Shotgun() + first call (cold)", lambda: new_sg().info())

    sg = new_sg()
    sg.info()
    timed("info() reused connection", sg.info)

    filters = []
    if PROJECT:
        proj = sg.find_one("Project", [["name", "is", PROJECT]]) or \
            sg.find_one("Project", [["code", "is", PROJECT]])
        if not proj:
            sys.exit(f"no project {PROJECT!r}")
        filters = [["project", "is", proj]]
    order = [{"field_name": "updated_at", "direction": "desc"}]
    timed("find Task x50 (reused)",
          lambda: sg.find("Task", filters, FIELDS, order=order, limit=50, page=1))
    timed("summarize Task count (reused)",
          lambda: sg.summarize("Task", filters, [{"field": "id", "type": "count"}]))
    timed("find Task x50 (new connection)",
          lambda: new_sg().find("Task", filters, FIELDS, order=order, limit=50))


if __name__ == "__main__":
    main()
