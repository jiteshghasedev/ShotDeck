"""flow_dcc.plates: the shot's newest plate and its Nuke render path."""

import os
import sys
import tempfile

import config

sys.path.insert(0, config.DCC_SOURCE_ROOT)

from flow_dcc import lock, picker, plates  # noqa: E402


def _touch(root, rel, mtime):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").close()
    os.utime(path, (mtime, mtime))


def test_the_newest_sequence_is_the_plate_with_its_frame_range():
    root = tempfile.mkdtemp()
    for f in (1001, 1002, 1003):
        _touch(root, f"v001/bg.{f:04d}.exr", 100)
        _touch(root, f"v002/bg.{f:04d}.exr", 200)
    _touch(root, "v002/notes.txt", 999)
    plate = plates.find_plate(root)
    assert plate == {"path": root.replace("\\", "/") + "/v002/bg.%04d.exr",
                     "first": 1001, "last": 1003}


def test_a_movie_counts_and_no_plates_is_none():
    root = tempfile.mkdtemp()
    assert plates.find_plate(root) is None
    assert plates.find_plate(os.path.join(root, "missing")) is None
    _touch(root, "ref/plate.mov", 50)
    assert plates.find_plate(root)["path"].endswith("/ref/plate.mov")
    assert plates.find_plate(root)["first"] is None
    assert plates.find_movie(root)["path"].endswith("/ref/plate.mov")

    _touch(root, "bg/bg.1001.exr", 10)        # older than the movie
    assert plates.find_plate(root)["path"].endswith("/bg/bg.%04d.exr")
    assert plates.find_movie(root)["path"].endswith("/ref/plate.mov")


def test_the_studio_plate_layout_finds_the_sequence_and_its_movie():
    root = tempfile.mkdtemp()
    folder = "AD1060_CP01_V01/v001/"
    for f in range(1009, 1016):
        _touch(root, folder + f"UAT6_AD1008_v001.{f}.exr", 100)
    _touch(root, folder + "UAT6_AD1008_v001.mov", 200)
    base = root.replace("\\", "/") + "/" + folder
    assert plates.find_plate(root) == {
        "path": base + "UAT6_AD1008_v001.%04d.exr", "first": 1009,
        "last": 1015}
    assert plates.find_movie(root)["path"] == base + "UAT6_AD1008_v001.mov"


def test_exr_frames_beat_a_newer_jpeg_and_a_jpeg_alone_still_loads():
    root = tempfile.mkdtemp()
    for f in (1001, 1002):
        _touch(root, f"review/v002/sh.{f}.jpg", 300)
    assert plates.find_plate(root)["path"].endswith("/review/v002/sh.%04d.jpg")
    for f in (1001, 1002):
        _touch(root, f"full/v001/sh.{f}.exr", 100)
    assert plates.find_plate(root)["path"].endswith("/full/v001/sh.%04d.exr")


def test_the_write_path_follows_the_script_name():
    class Ctx:
        entity_root = "/jobs/uat6/sequences/SEQ001/shots/AD1030"
    path = plates.write_path(Ctx())
    assert path.startswith(Ctx.entity_root + "/nuke/renders/")
    assert path.endswith(".%04d.exr") and "[value root.name]" in path
    named = plates.write_path(Ctx(), "/work/sh_comp_v0002.nk")
    assert named == Ctx.entity_root + "/nuke/renders/delivery/sh_comp_v0002/" \
        "for_approval/sh_comp_v0002/sh_comp_v0002.%04d.exr"
    assert plates.workfile_for(named, "/work/sh_comp_v0002.nk") == \
        Ctx.entity_root + "/nuke/renders/delivery/sh_comp_v0002/workfile/" \
        "sh_comp_v0002.nk"
    assert plates.workfile_for("/x/sh/sh.%04d.exr", "/w/sh.nk") is None
    Ctx.department = "prep"
    assert plates.write_path(Ctx(), "/w/sh_prep_v0001.nk").startswith(
        Ctx.entity_root + "/nuke/prep/renders/sh_prep_v0001/for_approval/")
    Ctx.entity_root = ""
    assert plates.write_path(Ctx()) is None


def test_render_versions_lists_this_scripts_render_folders_newest_first():
    shot = tempfile.mkdtemp().replace("\\", "/")

    class Ctx:
        entity_root = shot
    for name in ("AD1030_jitesh_comp_v0001", "AD1030_jitesh_comp_v0003",
                 "AD1030_ravi_comp_v0002"):
        os.makedirs(f"{shot}/nuke/renders/delivery/{name}/for_approval")
    os.makedirs(f"{shot}/nuke/renders/delivery/AD1030_jitesh_comp_v0002/workfile")
    assert plates.render_versions(Ctx(), "/w/AD1030_jitesh_comp_v0004.nk") \
        == ["AD1030_jitesh_comp_v0003", "AD1030_jitesh_comp_v0001"]
    assert len(plates.render_versions(Ctx())) == 3
    # Every script version from v0001 is offered, rendered or not.
    for name in ("AD1030_jitesh_comp_v0002.nk", "AD1030_jitesh_comp_v0004.nk",
                 "AD1030_jitesh_comp_v0004.nk.autosave",
                 "AD1030_ravi_comp_v0005.nk", "notes.txt"):
        _touch(shot, "nuke/comp/scene/" + name, 10)
    assert plates.render_versions(
        Ctx(), shot + "/nuke/comp/scene/AD1030_jitesh_comp_v0004.nk") == [
        "AD1030_jitesh_comp_v0004", "AD1030_jitesh_comp_v0003",
        "AD1030_jitesh_comp_v0002", "AD1030_jitesh_comp_v0001"]
    Ctx.entity_root = shot + "/missing"
    assert plates.render_versions(Ctx()) == []


# -- the Nuke side, against a stand-in nuke module --------------------------

class _Knob:
    def __init__(self, value=None):
        self._value = value

    def setValue(self, value):
        self._value = value

    def value(self):
        return self._value

    evaluate = value


class _Node:
    def __init__(self, inputs=(), **knobs):
        self.inputs = list(inputs)
        self._knobs = {k: _Knob(v) for k, v in knobs.items()}
        for k in ("file", "first", "last", "origfirst", "origlast", "file_type",
                  "create_directories", "first_frame", "last_frame"):
            self._knobs.setdefault(k, _Knob())
        self._knobs.setdefault("format", _Knob("HD_1080"))

    def __getitem__(self, name):
        return self._knobs[name]

    def knobs(self):
        return self._knobs

    def addKnob(self, knob):
        self._knobs[knob.name] = knob

    def xpos(self):
        return 0

    def ypos(self):
        return 0

    def setXYpos(self, x, y):
        pass

    def format(self):
        return _Format(640, 480, 1.0, "")       # what a Read reports: unnamed


class _NamedKnob(_Knob):
    def __init__(self, name, label=None):
        super().__init__()
        self.name = name

    def setTooltip(self, text):
        pass

    def setValues(self, items):
        self.items = list(items)


class _Format:
    def __init__(self, width, height, aspect, name):
        self._v = (width, height, aspect, name)

    def width(self):
        return self._v[0]

    def height(self):
        return self._v[1]

    def pixelAspect(self):
        return self._v[2]

    def name(self):
        return self._v[3]


def _fake_nuke(made):
    import types
    nuke = types.ModuleType("nuke")
    root = _Node(name="Root")
    root.name = lambda: "Root"
    nuke.root = lambda: root
    nuke.allNodes = lambda *a: list(made)

    def maker(cls):
        def make(**kw):
            node = _Node(**kw)
            node.Class = lambda: cls
            made.append(node)
            return node
        return make
    nuke.nodes = types.SimpleNamespace(Read=maker("Read"), Write=maker("Write"))
    nuke.message = lambda text: None
    nuke.Tab_Knob = nuke.Boolean_Knob = _NamedKnob

    def enumeration(name, label, items):
        knob = _NamedKnob(name)
        knob.setValues(items)
        knob.setValue(items[0])                 # Nuke starts on the first
        return knob
    nuke.Enumeration_Knob = enumeration
    nuke.formats = lambda: [_Format(1920, 1080, 1.0, "HD_1080")]
    nuke.added_formats = []
    nuke.addFormat = nuke.added_formats.append
    nuke.saved = []

    def save_as(path, overwrite=0):
        nuke.saved.append(path)
        root.name = lambda: path
    nuke.scriptSaveAs = save_as
    return nuke, root


def test_a_shot_tasks_first_script_is_built_and_saved_as_v0001():
    from flow_dcc.adapters import nuke as adapter
    shot = tempfile.mkdtemp()
    for f in (1001, 1050):
        _touch(shot, f"elements/plates/bg/bg.{f}.exr", 10)
    _touch(shot, "elements/plates/bg/bg.mov", 10)

    made = []
    fake, root = _fake_nuke(made)
    env = {"FLOW_ENTITY_ROOT": shot.replace("\\", "/"),
           "FLOW_ENTITY_TYPE": "Shot", "FLOW_ENTITY_NAME": "AD1030",
           "FLOW_TASK_ID": "42", "FLOW_STEP": "Comp",
           "FLOW_SOFTWARE": "nuke", "FLOW_USER": "jitesh",
           "FLOW_PROJECT_CODE": "UAT6", "FLOW_SEQUENCE": "SEQ001"}
    saved_env = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    sys.modules["nuke"] = fake
    kept = []
    real_keep_open, adapter._keep_open = adapter._keep_open, kept.append
    real_open = adapter.open_scene
    real_ask = picker.ask_start
    try:
        adapter.setup_empty_script()
        read, movie, write = made
        assert read.Class() == "Read" and read["file"].value().endswith(
            "/elements/plates/bg/bg.%04d.exr")
        assert movie.Class() == "Read" and movie["file"].value().endswith(
            "/elements/plates/bg/bg.mov")
        work = env["FLOW_ENTITY_ROOT"] + "/nuke/comp/scene/"
        script = work + "AD1030_jitesh_comp_v0001.nk"
        assert fake.saved == [script, script]   # named, then with the nodes
        assert kept == [script]                 # watched while Nuke starts
        assert (read["first"].value(), read["last"].value()) == (1001, 1050)
        assert (root["first_frame"].value(), root["last_frame"].value()) == \
            (1001, 1050)
        assert root["format"].value() == "Flow_640x480"     # named, no warning
        assert fake.added_formats == ["640 480 1.0 Flow_640x480"]
        assert write.inputs == [read]
        assert write["file"].value() == env["FLOW_ENTITY_ROOT"] + \
            "/nuke/renders/delivery/AD1030_jitesh_comp_v0001/for_approval/" \
            "AD1030_jitesh_comp_v0001/AD1030_jitesh_comp_v0001.%04d.exr"
        assert write[adapter.FOLLOW].value() is False   # the artist ticks it

        fake.allNodes = lambda *a: [write]          # unticked: Version Up keeps it
        adapter.save_scene(work + "AD1030_jitesh_comp_v0002.nk")
        assert "/AD1030_jitesh_comp_v0001/" in write["file"].value()
        write[adapter.FOLLOW].setValue(True)        # ticked: it follows
        adapter.save_scene(work + "AD1030_jitesh_comp_v0003.nk")
        assert "/delivery/AD1030_jitesh_comp_v0003/" in write["file"].value()
        del fake.saved[2:]

        existing = list(made)
        fake.allNodes = lambda *a: existing
        made.clear()
        adapter.setup_empty_script()      # the script is no longer empty
        assert made == []

        fake.allNodes = lambda *a: []
        root.name = lambda: "Root"                  # a fresh, untitled Nuke
        open(fake.saved[0], "w").close()
        opened = []
        adapter.open_scene = lambda path: opened.append(path) or path
        adapter._flow_started = False
        asked = []

        def ask(departments, current, files_for):
            asked.append((departments, current, files_for("comp")))
            return ("open", "comp", files_for("comp")[0]["path"])
        picker.ask_start = ask
        adapter.setup_empty_script()      # the shot has a script: the dialog
        assert made == [] and len(fake.saved) == 2
        assert opened == [script]         # opened as is, no new version
        departments, current, files = asked[0]
        assert departments[:3] == ["comp", "prep", "roto"]
        assert "matchmove" in departments
        assert current == "comp" and [f["path"] for f in files] == [script]

        lock.release_all()
        picker.ask_start = lambda *a: ("new", "roto", None)
        adapter.action_load_file()        # New, in another department
        roto = env["FLOW_ENTITY_ROOT"] + \
            "/nuke/roto/scene/jitesh/AD1030_jitesh_roto_v0001.nk"
        assert fake.saved[2:] == [roto, roto]   # with a plate and a Write
        assert [n.Class() for n in made] == ["Read", "Read", "Write"]
        assert made[2]["file"].value().startswith(
            env["FLOW_ENTITY_ROOT"] + "/nuke/roto/renders/AD1030_jitesh_roto_v0001/")
    finally:
        picker.ask_start = real_ask
        os.environ.pop("FLOW_DEPARTMENT", None)
        adapter.open_scene = real_open
        lock.release_all()
        adapter._keep_open = real_keep_open    # its timers outlive the fake
        adapter._flow_started = False
        del sys.modules["nuke"]
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_a_render_copies_its_script_into_workfile():
    from flow_dcc.adapters import nuke as adapter
    made = []
    fake, root = _fake_nuke(made)
    root.modified = lambda: False
    shot = tempfile.mkdtemp().replace("\\", "/")
    scene = shot + "/nuke/comp/scene/AD1030_jitesh_comp_v0002.nk"
    _touch(shot, "nuke/comp/scene/AD1030_jitesh_comp_v0002.nk", 10)
    frames = shot + "/nuke/renders/AD1030_jitesh_comp_v0002/for_approval/" \
        "AD1030_jitesh_comp_v0002/AD1030_jitesh_comp_v0002.%04d.exr"
    write = _Node(file=frames, disable=False)
    other = _Node(file="/elsewhere/out.%04d.exr", disable=False)
    fake.allNodes = lambda *a: [write, other]
    sys.modules["nuke"] = fake
    try:
        copied = adapter.snapshot_workfiles(scene)
    finally:
        del sys.modules["nuke"]
    target = shot + "/nuke/renders/AD1030_jitesh_comp_v0002/workfile/" \
        "AD1030_jitesh_comp_v0002.nk"
    assert copied == [target] and os.path.isfile(target)
    assert adapter.snapshot_workfiles("") == []


def test_a_write_can_render_into_an_older_version_again():
    from flow_dcc.adapters import nuke as adapter
    shot = tempfile.mkdtemp().replace("\\", "/")
    renders = shot + "/nuke/renders/delivery/"
    for v in (1, 2):
        os.makedirs(f"{renders}sh_comp_v000{v}/for_approval")
    script = shot + "/nuke/comp/scene/sh_comp_v0003.nk"
    made = []
    fake, root = _fake_nuke(made)
    write = _Node(file=renders + "x/x.%04d.exr")

    class Knob:
        def __init__(self, name, value=None):
            self._name, self._value = name, value

        def name(self):
            return self._name

        def value(self):
            return self._value

    fake.thisNode = lambda: write
    old_env = os.environ.get("FLOW_ENTITY_ROOT")
    os.environ["FLOW_ENTITY_ROOT"] = shot
    real_scene, adapter.current_scene = adapter.current_scene, lambda: script
    sys.modules["nuke"] = fake

    def change(name, value=None):
        fake.thisKnob = lambda: Knob(name, value)
        adapter._on_write_knob()
    try:
        change("showPanel")                     # old Write gets the Flow tab
        pick = write[adapter.RENDER_VERSION]
        assert pick.items == ["script version", "sh_comp_v0002",
                              "sh_comp_v0001"]
        pick.setValue("sh_comp_v0001")
        change(adapter.RENDER_VERSION, "sh_comp_v0001")
        assert write[adapter.FOLLOW].value() is False
        assert write["file"].value() == renders + \
            "sh_comp_v0001/for_approval/sh_comp_v0001/sh_comp_v0001.%04d.exr"
        write[adapter.FOLLOW].setValue(True)
        change(adapter.FOLLOW, True)            # ticking Follow goes back
        assert pick.value() == "script version"
        assert "/sh_comp_v0003/for_approval/" in write["file"].value()
        write[adapter.FOLLOW].setValue(False)   # unticked: the panel names it
        change("showPanel")
        assert pick.value() == "sh_comp_v0003"
        other =_Node(file="/elsewhere/out.%04d.exr")
        fake.thisNode = lambda: other
        change("showPanel")
        assert adapter.RENDER_VERSION not in other.knobs()
    finally:
        del sys.modules["nuke"]
        adapter.current_scene = real_scene
        if old_env is None:
            del os.environ["FLOW_ENTITY_ROOT"]
        else:
            os.environ["FLOW_ENTITY_ROOT"] = old_env


def test_opening_an_old_script_points_its_write_at_for_approval():
    # A pre-for_approval Write rendered to renders/<name>/ and Publish said
    # "no render yet": opening the script must re-point it, not the next save.
    from flow_dcc.adapters import common
    from flow_dcc.adapters import nuke as adapter
    shot = tempfile.mkdtemp().replace("\\", "/")
    name = "sh_jitesh_comp_v0001"
    script = shot + "/nuke/comp/scene/" + name + ".nk"
    renders = shot + "/nuke/renders/"
    made = []
    fake, root = _fake_nuke(made)
    old = _Node(file=f"{renders}{name}/{name}.%04d.exr")
    other = _Node(file="/elsewhere/out.%04d.exr")
    made += [old, other]
    old_env = os.environ.get("FLOW_ENTITY_ROOT")
    os.environ["FLOW_ENTITY_ROOT"] = shot
    real = (adapter.current_scene, adapter._after_startup, common.opening)
    adapter.current_scene = lambda: script
    adapter._after_startup = lambda func: None
    common.opening = lambda module, path: True
    sys.modules["nuke"] = fake
    try:
        adapter._on_load()
        assert old["file"].value() == \
            f"{renders}delivery/{name}/for_approval/{name}/{name}.%04d.exr"
        assert other["file"].value() == "/elsewhere/out.%04d.exr"
    finally:
        del sys.modules["nuke"]
        adapter.current_scene, adapter._after_startup, common.opening = real
        if old_env is None:
            del os.environ["FLOW_ENTITY_ROOT"]
        else:
            os.environ["FLOW_ENTITY_ROOT"] = old_env


def test_annotation_files_go_to_the_projects_reference_folder():
    from flow_dcc import review

    class Ctx:
        entity_root = tempfile.mkdtemp().replace("\\", "/") + \
            "/3cbien_Test/sequences/SEQ001/shots/MV_001_010_01040417_v001"
    project = Ctx.entity_root.split("/sequences/")[0]
    notes = project + "/Reference/Annotated_notes/"
    plate = "/x/MV_001_010_01040417_v001.%04d.exr"
    assert review.annotated_note_path(plate, 1001, Ctx()) == \
        notes + "MV_001_010_01040417_v001_1001_v001.jpg"
    _touch(notes, "MV_001_010_01040417_v001_1001_v001.jpg", 10)
    assert review.annotated_note_path(plate, 1001, Ctx()).endswith(
        "_1001_v002.jpg")
    assert review.annotated_note_path("/x/bg.1001.exr", 1001.0, Ctx()) \
        .endswith("/bg_1001_v001.jpg")
    assert review.annotated_note_path("Read3", 12, Ctx()).endswith(
        "/Read3_12_v001.jpg")
    Ctx.entity_root = "/elsewhere/AD1030"
    assert review.annotated_note_path(plate, 1, Ctx()) is None


def test_a_roto_publish_copies_its_render_folder_to_elements():
    class Ctx:
        entity_root = tempfile.mkdtemp().replace("\\", "/")
        department = "roto"
    name = "AD1030_jitesh_roto_v0002"
    render = Ctx.entity_root + "/nuke/roto/renders/" + name
    _touch(render, "workfile/" + name + ".nk", 10)
    _touch(render, "for_approval/{0}/{0}.1001.exr".format(name), 10)
    assert plates.write_path(Ctx(), "/w/" + name + ".nk").startswith(
        render + "/for_approval/" + name + "/")
    copied = plates.publish_copy(render, Ctx())
    assert copied == Ctx.entity_root + "/elements/roto/" + name
    assert os.path.isfile(copied + "/workfile/" + name + ".nk")
    assert os.path.isfile(copied + "/for_approval/{0}/{0}.1001.exr".format(
        name))
    try:
        plates.publish_copy(render, Ctx())
        assert False, "a second publish must not overwrite the first"
    except ValueError:
        pass
    Ctx.department = "comp"
    assert plates.publish_copy(render, Ctx()) is None
