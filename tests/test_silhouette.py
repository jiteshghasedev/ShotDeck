"""flow_dcc's Silhouette adapter against a stand-in `fx` module."""

import os
import sys
import tempfile
import types

import config

sys.path.insert(0, config.DCC_SOURCE_ROOT)

from flow_dcc import lock, plates, version_publish  # noqa: E402
from flow_dcc.adapters import common  # noqa: E402


def _touch(root, rel):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").close()


class _Prop:
    def __init__(self, value):
        self.value = value


class _Source:
    def __init__(self, path):
        self._path, self.label = path, ""

    def property(self, name):
        return _Prop(self._path)


def _fake_fx():
    fx = types.ModuleType("fx")
    fx.gui = True
    fx.saved, fx.loaded, fx.shown, fx.exported = [], [], [], []

    class Project:
        def __init__(self):
            self.path, self.sources, self.is_modified = "", [], False

        def addItem(self, item):
            self.sources.append(item)

        def save(self, path=None):
            # A .sfx project is a folder holding project.sfx.
            target = path or os.path.dirname(self.path)
            os.makedirs(target, exist_ok=True)
            open(os.path.join(target, "project.sfx"), "w").close()
            self.path = target.replace("\\", "/") + "/project.sfx"
            fx.saved.append(target)

    fx.Project, fx.Source = Project, _Source
    fx.state = {"project": None}
    fx.activeProject = lambda: fx.state["project"]
    fx.setActiveProject = lambda p: fx.state.update(project=p)

    def load(path):
        fx.loaded.append(path)
        project = Project()
        project.path = path + "/project.sfx"
        fx.state["project"] = project
    fx.loadProject = load
    fx.displayInformation = lambda text, title=None: fx.shown.append(text)
    fx.askQuestion = lambda *a: True
    fx.selection = lambda: ["shape1"]

    class Exporter:
        can_export = True

        def __init__(self, name):
            self.name = name

        def export(self, path):
            fx.exported.append((self.name, path))
            open(path, "w").close()
    fx.io_modules = {n: Exporter(n) for n in
                     ("Nuke 9+ Shapes", "Silhouette Shapes",
                      "Nuke 6.2+ Shapes")}
    return fx


def test_a_sequence_is_named_the_way_silhouette_reads_it():
    assert plates.bracket_range("/p/bg.%04d.exr", 1001, 1050) == \
        "/p/bg.[1001-1050].exr"
    assert plates.bracket_range("/p/bg.%d.png", 1, 12) == "/p/bg.[1-12].png"
    assert plates.bracket_range("/p/bg.mov", None, None) == "/p/bg.mov"


def test_a_roto_project_is_built_published_and_its_splines_exported():
    from flow_dcc.adapters import silhouette as adapter
    shot = tempfile.mkdtemp().replace("\\", "/")
    for f in (1001, 1002):
        _touch(shot, "elements/plates/bg/bg.{0}.exr".format(f))
    env = {"FLOW_ENTITY_ROOT": shot, "FLOW_ENTITY_TYPE": "Shot",
           "FLOW_ENTITY_NAME": "AD1030_v001", "FLOW_TASK_ID": "42",
           "FLOW_STEP": "Roto", "FLOW_SOFTWARE": "silhouette",
           "FLOW_USER": "jitesh", "FLOW_ARTIST": "jitesh",
           "FLOW_PROJECT_NAME": "UAT6", "FLOW_TASK_NAME": "Roto",
           "FLOW_USER_EMAIL": "jitesh@5and8.ai"}
    saved_env = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    fx = _fake_fx()
    sys.modules["fx"] = fx
    started, watched = [], []
    real_start, real_watch = version_publish.start, common.watch_publish
    version_publish.start = lambda job, runner, tool: started.append(
        (job, runner, tool)) or "process"
    common.watch_publish = lambda *a: watched.append(a)
    version_publish.QUEUE_DIR = tempfile.mkdtemp()
    try:
        path = adapter._start()
        name = "AD1030_jitesh_roto_v0001"
        work = shot + "/nuke/roto/scene/jitesh/" + name + ".sfx"
        assert path == work and adapter.current_scene() == work
        assert os.path.isfile(work + "/project.sfx")
        sources = fx.activeProject().sources
        assert [s._path for s in sources] == [
            shot + "/elements/plates/bg/bg.[1001-1002].exr"]

        # mb and nmb rendered where Render Path says, each published as its
        # own Version; the scene is published once, with the first.
        renders = shot + "/nuke/roto/renders/" + name + "/for_approval/"
        for p in ("mb", "nmb"):
            frames = os.path.dirname(plates.write_path(
                adapter.context.get(), work, "_" + p))
            assert frames == renders + name + "_" + p
            _touch(frames, "{0}_{1}.1001.exr".format(name, p))
        real_pass = adapter.ask_pass
        roto = shot + "/elements/roto/" + name
        try:
            for p in ("mb", "nmb"):
                adapter.ask_pass = lambda title, p=p: p
                job = adapter.action_publish()
                assert job["name"] == name + "_" + p
                assert job["frames"] == "{0}/for_approval/{1}_{2}/{1}_{2}" \
                    ".%04d.exr".format(roto, name, p)
                assert "Publishing {0}_{1}".format(name, p) in fx.shown[-1]
            assert "already" in fx.shown[-1]
            assert adapter.action_publish() is None     # nmb again: refused
            assert "Already published" in fx.shown[-1]
            adapter.ask_pass = lambda title: None
            assert adapter.action_publish() is None     # cancelled
        finally:
            adapter.ask_pass = real_pass
        assert [j["name"] for j, _, _ in started] == [
            name + "_mb", name + "_nmb"]
        _, runner, tool = started[0]
        assert tool == "ffmpeg" and "python" in runner[0]   # python3 on Linux
        assert os.path.isfile(roto + "/workfile/" + name +
                              ".sfx/project.sfx")
        assert os.path.isfile(shot + "/nuke/roto/publish/" + name +
                              ".sfx/project.sfx")

        class _Widgets:
            class QInputDialog:
                @staticmethod
                def getItem(*a):
                    return "Nuke 9+ Shapes", True
        real_qt, adapter._qt = adapter._qt, lambda: (None, _Widgets)
        real_window, adapter._main_window = adapter._main_window, \
            lambda: None
        try:
            adapter.export_splines()
            splines = shot + "/nuke/roto/splines/" + name + ".nk"
            assert fx.exported == [("Nuke 9+ Shapes", splines)]
            assert os.path.isfile(splines) and "exported:" in fx.shown[-1]
            # An exporter that writes nothing is reported, not a success.
            fx.io_modules["Nuke 9+ Shapes"].export = lambda path: None
            adapter.export_splines()
            assert "exported nothing" in fx.shown[-1]
            assert not os.path.exists(splines)
        finally:
            adapter._qt, adapter._main_window = real_qt, real_window
    finally:
        version_publish.start, common.watch_publish = real_start, real_watch
        adapter._flow_started = False
        lock.release_all()
        del sys.modules["fx"]
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_render_path_sets_the_session_output_nodes():
    from flow_dcc.adapters import silhouette as adapter

    class Node:
        def __init__(self, type, props):
            self.type, self.label, self.props = type, type, props

        def property(self, name):
            return self.props.get(name)

    output, blur = Node("OutputNode", {"path": _Prop("")}), \
        Node("BlurNode", {"path": _Prop("")})
    fx = types.ModuleType("fx")
    fx.activeSession = lambda: types.SimpleNamespace(nodes=[output, blur])
    fx.beginUndo = fx.endUndo = lambda *a: None
    sys.modules["fx"] = fx
    try:
        frames = tempfile.mkdtemp().replace("\\", "/") + \
            "/for_approval/sh_mb/sh_mb.####.exr"
        assert adapter.set_output_path(frames) == ["OutputNode"]
        assert output.props["path"].value == frames
        assert blur.props["path"].value == ""
        assert os.path.isdir(os.path.dirname(frames))
        fx.activeSession = lambda: None
        assert adapter.set_output_path(frames) == []
    finally:
        del sys.modules["fx"]
