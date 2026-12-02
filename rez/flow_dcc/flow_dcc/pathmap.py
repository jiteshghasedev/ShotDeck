"""Linux and Windows names for the same studio paths.

Linux machines see the shares as /jobs and /software; Windows machines map
the same shares to J: and S:. So /jobs/UAT6/x is J:/UAT6/x. Paths are kept
in their Linux form in ShotGrid, and local() turns a path from either OS
into this machine's form when it is about to touch the disk.

FLOW_PATH_MAP overrides the pairs: "/jobs=J:;/software=S:".

The Flow app keeps an identical copy at the repo root (pathmap.py): the app
and flow_dcc ship separately. tests/test_pathmap.py checks they match.
"""

import os
import sys

DEFAULT_MAP = "/jobs=J:;/software=S:"


def pairs():
    """[(linux root, windows root)], from FLOW_PATH_MAP."""
    found = []
    for item in os.environ.get("FLOW_PATH_MAP", DEFAULT_MAP).split(";"):
        if "=" in item:
            linux, windows = item.split("=", 1)
            found.append((linux.strip().rstrip("/"),
                          windows.strip().rstrip("/\\")))
    return found


def _swap(path, roots):
    """path with its root replaced, or path as it was when no root fits.
    Windows roots match in any case and with either slash."""
    if not path:
        return path
    text = path.replace("\\", "/") if ":" in path[:3] else path
    for source, target in roots:
        head = text[:len(source)]
        same = head.lower() == source.lower() if ":" in source \
            else head == source
        rest = text[len(source):]
        if same and (not rest or rest.startswith("/")):
            return target + (rest or "/")
    return path


def to_windows(path):
    return _swap(path, pairs())


def to_linux(path):
    return _swap(path, [(w, l) for l, w in pairs()])


def local(path, windows=None):
    """path as this machine names it: J:/x on Windows, /jobs/x on Linux."""
    if windows is None:
        windows = sys.platform == "win32"
    return to_windows(path) if windows else to_linux(path)
