#!/usr/bin/env python3
"""Time each ShotGrid call Flow makes to show an artist's tasks. Read-only.

Same SGClient methods, same order as ui/main_window.py: bootstrap, home
page open tasks, their notes and latest versions, the search list, then
every project page the artist has tasks on (or just the one named), then
lists those tasks. Run on Linux and Windows and compare.

    python tools/task_load_timing.py [artist email] [project name]
"""

import os
import platform
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import notes_service  # noqa: E402
from sg_client import MINE, SGClient  # noqa: E402

EMAIL = sys.argv[1] if len(sys.argv) > 1 else "jitesh@5and8.ai"
PROJECT = sys.argv[2] if len(sys.argv) > 2 else None
total = 0.0


def step(name, fn, *args):
    global total
    t = time.perf_counter()
    result = fn(*args)
    ms = (time.perf_counter() - t) * 1000
    total += ms
    rows = len(result) if isinstance(result, list) else ""
    print(f"{name:<36} {ms:9.1f} ms  {rows}")
    return result


def main():
    print(f"{platform.system()} {platform.release()}  python {platform.python_version()}\n")
    sg = SGClient()  # connects lazily: resolve_owner pays the handshake

    owner = step("resolve_owner", sg.resolve_owner, EMAIL)
    if not owner:
        sys.exit(f"no ShotGrid user for {EMAIL}")
    step("artist_name", sg.artist_name, owner, None)
    projects = step("active_projects", sg.active_projects)
    step("task_statuses", sg.task_statuses)

    tasks = step("open_tasks (home)", sg.open_tasks, MINE)
    if tasks:
        step("notes task_summary", notes_service.NotesService(sg).task_summary, tasks)
        step("latest_versions_for_tasks", sg.latest_versions_for_tasks,
             [t["id"] for t in tasks])
    every = step("all_my_tasks (search)", sg.all_my_tasks)

    if PROJECT:
        pages = [p for p in projects if PROJECT in (p.get("name"), p.get("code"))]
        if not pages:
            sys.exit(f"{PROJECT!r} is not an active project")
    else:
        mine = {(t.get("project") or {}).get("id") for t in every}
        pages = [p for p in projects if p["id"] in mine]
    for project in pages:
        print(f"-- {project['name']}")
        step("  software_for_project", sg.software_for_project, project)
        step("  my_tasks (project page)", sg.my_tasks, project, None, MINE)

    print(f"\n{'total':<36} {total:9.1f} ms  (Flow runs some of these in parallel)")

    print(f"\nAll {len(every)} tasks for {EMAIL}:")
    for t in sorted(every, key=lambda t: ((t.get("project") or {}).get("name") or "",
                                          (t.get("entity") or {}).get("name") or "")):
        print(f"  {(t.get('project') or {}).get('name') or '':<24}"
              f" {(t.get('entity') or {}).get('name') or '':<40}"
              f" {t.get('content') or '':<20} {t.get('sg_status_list') or '':<6}"
              f" due {t.get('due_date') or '-'}")


if __name__ == "__main__":
    main()
