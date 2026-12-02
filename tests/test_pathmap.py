"""pathmap: the same studio path on Linux (/jobs) and Windows (J:)."""

import contextlib
import os

import config
import pathmap

HERE = os.path.dirname(os.path.abspath(__file__))


@contextlib.contextmanager
def _mapped(value=pathmap.DEFAULT_MAP):
    """FLOW_PATH_MAP set for one test; run.py leaves it off for the rest."""
    old = os.environ.get("FLOW_PATH_MAP")
    os.environ["FLOW_PATH_MAP"] = value
    try:
        yield
    finally:
        if old is None:
            del os.environ["FLOW_PATH_MAP"]
        else:
            os.environ["FLOW_PATH_MAP"] = old


def test_linux_and_windows_roots_swap_both_ways():
    with _mapped():
        assert pathmap.to_windows("/jobs/UAT6/shots/AD1030") == \
            "J:/UAT6/shots/AD1030"
        assert pathmap.to_windows("/software/packages/dcc") == \
            "S:/packages/dcc"
        assert pathmap.to_windows("/jobs") == "J:/"
        assert pathmap.to_linux("J:/UAT6/x.exr") == "/jobs/UAT6/x.exr"
        assert pathmap.to_linux(r"j:\UAT6\x.exr") == "/jobs/UAT6/x.exr"
        assert pathmap.to_linux(r"S:\pipeline\bin\ffmpeg.exe") == \
            "/software/pipeline/bin/ffmpeg.exe"


def test_only_whole_roots_and_mapped_ones_change():
    with _mapped():
        assert pathmap.to_windows("/jobsite/x") == "/jobsite/x"
        assert pathmap.to_windows("/Jobs/x") == "/Jobs/x", \
            "Linux is case-sensitive"
        assert pathmap.to_windows("/home/me/x") == "/home/me/x"
        assert pathmap.to_linux("C:/Users/me") == "C:/Users/me"
        for empty in ("", None):
            assert pathmap.to_linux(empty) == empty


def test_local_follows_the_machine_and_the_map_is_configurable():
    with _mapped():
        assert pathmap.local("/jobs/x", windows=True) == "J:/x"
        assert pathmap.local("J:/x", windows=False) == "/jobs/x"
        assert pathmap.local("/jobs/x", windows=False) == "/jobs/x"
    with _mapped("/mnt/jobs=P:"):
        assert pathmap.to_windows("/mnt/jobs/x") == "P:/x"
        assert pathmap.to_windows("/jobs/x") == "/jobs/x"
    with _mapped(""):
        assert pathmap.local("/jobs/x", windows=True) == "/jobs/x"


def test_the_app_and_flow_dcc_carry_the_same_module():
    with open(os.path.join(os.path.dirname(HERE), "pathmap.py")) as a, \
            open(os.path.join(config.DCC_SOURCE_ROOT, "flow_dcc",
                              "pathmap.py")) as b:
        assert a.read() == b.read(), "copy pathmap.py over the other one"


def test_shotgrid_rows_come_back_with_this_machines_paths():
    import sg_client

    class Conn:
        def find(self, *a, **kw):
            return [{"sg_path_to_movie": "/jobs/UAT6/a.mov",
                     "code": "/jobs/x"},
                    {"path": {"local_path": "/jobs/UAT6/a.nk", "name": "a"}}]

        def find_one(self, *a, **kw):
            return None

    real = pathmap.local
    pathmap.local = lambda p: real(p, windows=True)
    try:
        with _mapped():
            conn = sg_client.local_paths(Conn())
            movie, published = conn.find("Version", [])
        assert movie == {"sg_path_to_movie": "J:/UAT6/a.mov",
                         "code": "/jobs/x"}
        assert published["path"]["local_path"] == "J:/UAT6/a.nk"
        assert conn.find_one("Version", []) is None
        with _mapped(""):
            plain = Conn()
            assert sg_client.local_paths(plain) is plain
            assert "find" not in vars(plain), "no map: left alone"
    finally:
        pathmap.local = real


def test_shotgrid_gets_the_linux_form_from_a_windows_publish():
    import sys
    sys.path.insert(0, config.DCC_SOURCE_ROOT)
    from flow_dcc import version_publish

    created = {}

    class SG:
        def create(self, entity, data):
            created.update(data)
            return {"id": 7}

        def find_one(self, *a, **kw):
            return None

    job = {"name": "sh_v001", "frames": "J:/UAT6/r/sh_v001.%04d.exr",
           "movie": "J:/UAT6/r/sh_v001.mov", "first": 1001, "last": 1002,
           "project": {"type": "Project", "id": 1}, "entity": None,
           "task": {"type": "Task", "id": 2}, "email": "",
           "_file": os.devnull}
    real_save = version_publish.save
    version_publish.save = lambda job: None
    try:
        with _mapped():
            version_publish._create_version(SG(), job)
    finally:
        version_publish.save = real_save
    assert created["sg_path_to_frames"] == "/jobs/UAT6/r/sh_v001.%04d.exr"
    assert created["sg_path_to_movie"] == "/jobs/UAT6/r/sh_v001.mov"
