"""PyInstaller runtime hook: the two things flow.sh does for a source run
that a frozen binary would otherwise miss.

Runs before main.py, so config.py sees the credentials at import time.
"""

import os
import sys

# PySide6 renders the tiles wrong under Rocky 9's wayland session.
if sys.platform.startswith("linux"):
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")

# ShotGrid credentials, one file per workstation that only Flow users can
# read: /etc/sgdesk/sgdesk.env (root-owned, DEPLOY-ROCKY9 §5), or on Windows
# C:\ProgramData\Flow\sgdesk.env (IT sets its ACL). Same file flow.sh
# sources; KEY=value lines, # comments, optional quotes. Variables already
# set (GPO, the user) win.
_ENV_FILE = os.environ.get("FLOW_ENV_FILE") or (
    os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Flow",
                 "sgdesk.env")
    if sys.platform == "win32" else "/etc/sgdesk/sgdesk.env")
try:
    with open(_ENV_FILE) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key.startswith("export "):
                key = key[7:].strip()
            os.environ.setdefault(key, value.strip().strip("'\""))
except OSError:
    pass    # No file on a dev box; SGClient reports the missing key itself.


# PyInstaller runs a runtime hook as "__main__" too, so the self-check has to
# stay out of the frozen app -- there is no source file to re-read in there.
if __name__ == "__main__" and not getattr(sys, "frozen", False):
    # python tools/build/rthook_flow.py -- checks the env-file parser
    # against the shapes sgdesk.env actually takes.
    import tempfile
    sample = ("# comment\n"
              "\n"
              "SG_SCRIPT_KEY=abc123\n"
              "export SG_URL='https://x.shotgrid.autodesk.com'\n"
              'FLOW_REZ_REQUEST="python-3.11 PySide6"\n'
              "  SPACED  =  value  \n"
              "novalue\n")
    with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as fh:
        fh.write(sample)
        path = fh.name
    for key in ("SG_SCRIPT_KEY", "SG_URL", "FLOW_REZ_REQUEST", "SPACED"):
        os.environ.pop(key, None)
    os.environ["FLOW_ENV_FILE"] = path
    exec(open(__file__).read().split('if __name__')[0])
    assert os.environ["SG_SCRIPT_KEY"] == "abc123", os.environ["SG_SCRIPT_KEY"]
    assert os.environ["SG_URL"] == "https://x.shotgrid.autodesk.com"
    assert os.environ["FLOW_REZ_REQUEST"] == "python-3.11 PySide6"
    assert os.environ["SPACED"] == "value"
    assert "novalue" not in os.environ
    os.unlink(path)
    print("rthook parser OK")
