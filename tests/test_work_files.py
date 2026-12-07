"""A task's work files: listing every artist's, Load File, and the launch
that opens the artist's newest or creates their v0001."""

import json
import os
import sys
import tempfile
import types

import config

sys.path.insert(0, config.DCC_SOURCE_ROOT)

from flow_dcc import lock, paths, picker, versioning  # noqa: E402
from flow_dcc.adapters import common  # noqa: E402

ENV = {"FLOW_ENTITY_TYPE": "Shot", "FLOW_ENTITY_NAME": "AD1030",
       "FLOW_TASK_ID": "42", "FLOW_STEP": "Anim", "FLOW_SOFTWARE": "maya",
       "FLOW_USER": "jitesh", "FLOW_PROJECT_CODE": "UAT6",
       "FLOW_SEQUENCE": "SEQ001"}
LEGACY = "uat6_SEQ001_AD1030_anim"


def _with_shot(test):
    def run():
        shot = tempfile.mkdtemp().replace("\\", "/")
        env = dict(ENV, FLOW_ENTITY_ROOT=shot)
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            test(shot, shot + "/maya/scenes/anim")
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    run.__name__ = test.__name__
    return run


def _touch(folder, name, mtime=100):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    open(path, "w").close()
    os.utime(path, (mtime, mtime))


@_with_shot
def test_every_artists_files_are_listed_and_versions_are_per_artist(shot, work):
    _touch(work, "AD1030_jitesh_Anim_v0001.ma", 100)
    _touch(work, "AD1030_rahul_Anim_v0002.ma", 200)
    _touch(work, "AD1030_rahul_Anim_v0002.ma~", 300)          # backup, not work
    _touch(work, "AD1030_jitesh_Anim_v0003.mb", 300)          # other extension
    _touch(work, "AD1030_jitesh_layout_v0009.ma")   # other task

    files = paths.task_files()
    assert [(f["version"], f["user"]) for f in files] == \
        [(2, "rahul"), (1, "jitesh")]
    assert files[0]["path"] == work + "/" + "AD1030_rahul_Anim_v0002.ma"
    assert [f["user"] for f in paths.artist_files()] == ["jitesh"]
    assert paths.existing_versions() == [1]               # rahul's v0002 is his
    assert versioning.next_scene_path().endswith("AD1030_jitesh_Anim_v0002.ma")

    rows = picker.rows(files)
    assert rows[0][:2] == ("v0002", "rahul") and rows[0][4].endswith(".ma")
    assert rows[0][3] == ""                               # nobody has it open
    assert len(rows[0][2]) == len("2026-11-02 14:05")


class _Host(types.ModuleType):
    """Stand-in adapter: records what Flow asked the DCC to do."""

    def __init__(self, scene=""):
        super().__init__("host")
        self.scene, self.saved, self.opened, self.shown = scene, [], [], []
        self.told, self.answer = [], True

    def current_scene(self):
        return self.scene

    def save_scene(self, path):
        self.saved.append(path)
        return path

    def open_scene(self, path):
        self.opened.append(path)
        return path

    def pick_file(self, files):
        self.shown.append(files)
        return files[-1]["path"]

    def message(self, text):
        self.told.append(text)

    def confirm(self, text):
        self.told.append(text)
        return self.answer


@_with_shot
def test_the_first_launch_on_a_task_saves_an_empty_v0001(shot, work):
    host = _Host()
    path = common.start(host)
    assert path == work + "/" + "AD1030_jitesh_Anim_v0001.ma"
    assert host.saved == [path] and os.path.isdir(work)
    assert common.start(host) is None and len(host.saved) == 1   # once
    assert os.path.isfile(lock.lock_path(path))           # and it is held
    lock.release_all()
    assert not os.path.exists(lock.lock_path(path))


@_with_shot
def test_a_launch_opens_the_artists_newest_file_as_it_is(shot, work):
    _touch(work, "AD1030_rahul_Anim_v0003.ma", 300)
    _touch(work, "AD1030_jitesh_Anim_v0001.ma", 100)
    _touch(work, "AD1030_jitesh_Anim_v0002.ma", 200)
    host = _Host()
    common.start(host)
    assert host.saved == [] and host.shown == []          # no picker, no new version
    assert host.opened == [work + "/" + "AD1030_jitesh_Anim_v0002.ma"]

    common.load_file(host)                  # the menu entry, any artist's file
    assert [f["version"] for f in host.shown[0]] == [3, 2, 1]
    assert len(host.opened) == 2
    lock.release_all()


@_with_shot
def test_an_artist_new_to_a_task_gets_their_own_v0001(shot, work):
    _touch(work, "AD1030_rahul_Anim_v0003.ma", 300)
    host = _Host()
    path = common.start(host)
    assert path == work + "/" + "AD1030_jitesh_Anim_v0001.ma"
    assert host.saved == [path] and host.opened == [] and host.shown == []
    lock.release_all()


@_with_shot
def test_a_launch_that_opened_a_scene_is_left_alone(shot, work):
    host = _Host(scene=work + "/somebody.ma")
    assert common.start(host) is None
    assert host.saved == [] and host.shown == []


def _foreign_lock(path, user, host="ws-14", pid=4242):
    with open(lock.lock_path(path), "w") as f:
        json.dump({"user": user, "host": host, "pid": pid,
                   "time": "2026-11-02 14:05"}, f)


@_with_shot
def test_a_file_someone_else_has_open_cannot_be_opened(shot, work):
    _touch(work, "AD1030_rahul_Anim_v0001.ma")
    _touch(work, "AD1030_jitesh_Anim_v0002.ma")
    rahuls, mine = (work + "/AD1030_" + n for n in
                    ("rahul_Anim_v0001.ma", "jitesh_Anim_v0002.ma"))
    _foreign_lock(rahuls, "rahul")

    held = picker.rows(paths.task_files())[1][3]
    assert held == "rahul on ws-14 since 2026-11-02 14:05"
    host = _Host()
    assert common.open_path(host, rahuls) is None
    assert host.opened == [] and "rahul on ws-14" in host.told[0]
    assert json.load(open(lock.lock_path(rahuls)))["user"] == "rahul"

    assert common.open_path(host, mine) == mine           # free: opens
    assert lock.holder(mine) is None and os.path.isfile(lock.lock_path(mine))

    with open(rahuls, "a"):
        pass
    os.remove(lock.lock_path(rahuls))                     # rahul closed it
    host.answer = False                     # "no, keep it as rahul's file"
    assert common.open_path(host, rahuls) == rahuls
    assert "rahul's file" in host.told[-1] and host.saved == []
    assert not os.path.exists(lock.lock_path(mine))       # moved with us
    lock.release_all()


@_with_shot
def test_my_own_lock_from_another_machine_can_be_taken_over(shot, work):
    _touch(work, "AD1030_jitesh_Anim_v0001.ma")
    path = work + "/" + "AD1030_jitesh_Anim_v0001.ma"
    _foreign_lock(path, "jitesh")

    host = _Host()
    host.answer = False                                   # "no, leave it"
    assert common.open_path(host, path) is None and host.opened == []
    host.answer = True
    assert common.open_path(host, path) == path
    assert json.load(open(lock.lock_path(path)))["host"] == lock.me()["host"]
    lock.release_all()


@_with_shot
def test_an_idle_lock_frees_the_file_and_a_reviewer_can_take_a_live_one(
        shot, work):
    import time
    _touch(work, "AD1030_rahul_Anim_v0001.ma")
    path = work + "/" + "AD1030_rahul_Anim_v0001.ma"
    _foreign_lock(path, "rahul")
    info = json.load(open(lock.lock_path(path)))
    info["seen"] = time.time() - (lock.IDLE_MINUTES * 60 + 5)   # gone idle
    json.dump(info, open(lock.lock_path(path), "w"))
    assert lock.holder(path) is None
    host = _Host()
    host.answer = False                         # keep it as rahul's file
    assert common.open_path(host, path) == path
    assert lock.touch(path)                     # mine now: kept fresh
    assert not lock.stale(json.load(open(lock.lock_path(path))))
    lock.release_all()

    _foreign_lock(path, "rahul")                # live, no heartbeat yet
    common._reviewer[42] = True                 # this artist reviews task 42
    try:
        host = _Host()
        host.answer = True
        assert common.open_path(host, path)
        assert "You review this task" in host.told[0]
        assert lock.holder(path) is None        # rahul's lock is gone
    finally:
        common._reviewer.clear()
        lock.release_all()
    assert not lock.touch(path)                 # released: not mine


@_with_shot
def test_an_idle_session_gives_its_lock_up_and_warns_on_return(shot, work):
    """The once-a-minute check Nuke and Silhouette both run."""
    import time
    _touch(work, "AD1030_jitesh_Anim_v0001.ma")
    path = work + "/AD1030_jitesh_Anim_v0001.ma"
    host = _Host(scene=path)
    lock.take(path)
    now = time.time()
    common._idle.update(active=now, released=None, told=None)
    try:
        common.idle_tick(host, now + 60)                   # working
        assert lock.touch(path)
        away = now + lock.IDLE_MINUTES * 60 + 5
        common.idle_tick(host, away)                       # idle: released
        assert not os.path.exists(lock.lock_path(path))
        common._idle["active"] = away                      # back, file free
        common.idle_tick(host, away + 60)
        assert lock.touch(path) and not host.told
        lock.release(path)                                 # a lead took it
        _foreign_lock(path, "lead")
        common.idle_tick(host, away + 120)
        common.idle_tick(host, away + 180)                 # told once only
        assert len(host.told) == 1 and "Save As" in host.told[0]
    finally:
        lock.release_all()


@_with_shot
def test_a_crashed_session_on_this_machine_does_not_block(shot, work):
    if os.name != "posix":
        return                     # no safe liveness check on Windows
    _touch(work, "AD1030_rahul_Anim_v0001.ma")
    path = work + "/" + "AD1030_rahul_Anim_v0001.ma"
    _foreign_lock(path, "rahul", host=lock.me()["host"], pid=2 ** 22 + 7)
    assert lock.holder(path) is None
    assert common.open_path(_Host(), path) == path
    lock.release_all()


@_with_shot
def test_old_names_still_count_and_logins_may_hold_underscores(shot, work):
    _touch(work, LEGACY + "_jitesh_v0003.ma", 100)        # named before 1.6
    _touch(work, "SEQ001_AD1030_jitesh_anim_v0004.ma", 150)  # 1.6 name
    _touch(work, "AD1030_j_smith_Anim_v0005.ma", 200)
    files = paths.task_files()
    assert [(f["version"], f["user"]) for f in files] == \
        [(5, "j_smith"), (4, "jitesh"), (3, "jitesh")]
    # jitesh's next file carries on from their old v0004, under the new name
    assert versioning.next_scene_path() == \
        work + "/AD1030_jitesh_Anim_v0005.ma"


@_with_shot
def test_names_carry_the_first_name_and_a_short_department(shot, work):
    mm = shot + "/maya/scenes/matchmove"
    os.environ.update(FLOW_DEPARTMENT="matchmove", FLOW_USER="jitesh.g",
                      FLOW_ARTIST="Jitesh")
    try:
        # files the login saved before 1.7 are still this artist's
        _touch(mm, "SEQ001_AD1030_jitesh.g_matchmove_v0002.ma")
        assert versioning.next_scene_path() == \
            mm + "/AD1030_jitesh_MM_v0003.ma"
        del os.environ["FLOW_ARTIST"]       # an older Flow: login before "."
        assert paths.scene_name(1) == "AD1030_jitesh_MM_v0001.ma"
    finally:
        os.environ.pop("FLOW_DEPARTMENT")
        os.environ.pop("FLOW_ARTIST", None)
        os.environ["FLOW_USER"] = "jitesh"
    assert paths.department_code("animation") == "Anim"
    assert paths.department_code("comp") == "comp"


@_with_shot
def test_the_shots_ingest_version_is_left_out_of_names(shot, work):
    os.environ["FLOW_ENTITY_NAME"] = "MV_003_010_02085217_v001"
    try:
        # a 1.7 file with the double version still counts as this artist's
        _touch(work, "MV_003_010_02085217_v001_jitesh_Anim_v0004.ma")
        _touch(work, "MV_003_010_02085217_v001_rahul_Anim_v0009.ma")
        assert [(f["version"], f["user"]) for f in paths.task_files()] == \
            [(9, "rahul"), (4, "jitesh")]
        assert versioning.next_scene_path() == \
            work + "/MV_003_010_02085217_jitesh_Anim_v0005.ma"
        _touch(work, "MV_003_010_02085217_jitesh_Anim_v0005.ma")
        assert paths.existing_versions() == [4, 5]
    finally:
        os.environ["FLOW_ENTITY_NAME"] = "AD1030"


@_with_shot
def test_opening_another_artists_file_offers_a_copy_as_mine(shot, work):
    _touch(work, "AD1030_rahul_Anim_v0003.ma")
    _touch(work, "AD1030_jitesh_Anim_v0001.ma")
    rahuls = work + "/AD1030_rahul_Anim_v0003.ma"
    host = _Host()
    path = common.open_path(host, rahuls)
    assert path == work + "/AD1030_jitesh_Anim_v0002.ma"
    assert host.saved == [path] and "rahul's file" in host.told[0]
    assert common.offer_own_copy(host, rahuls) == rahuls      # asked once
    assert len(host.saved) == 1
    lock.release_all()


@_with_shot
def test_a_picked_department_has_its_own_folder_and_versions(shot, work):
    roto = shot + "/maya/scenes/roto"
    _touch(roto, "AD1030_jitesh_roto_v0002.ma")
    _touch(work, "AD1030_jitesh_Anim_v0007.ma")
    assert [f["version"] for f in paths.department_files("Roto")] == [2]
    os.environ["FLOW_DEPARTMENT"] = "roto"
    try:
        assert versioning.next_scene_path() == \
            roto + "/jitesh/AD1030_jitesh_roto_v0003.ma"   # own folder
    finally:
        del os.environ["FLOW_DEPARTMENT"]
    assert paths.work_dir() == work                       # back to the step
    os.environ.update(FLOW_STEP="RotoPrep", FLOW_SOFTWARE="nuke")
    try:                                                  # RotoPrep is prep
        assert versioning.next_scene_path() ==             shot + "/nuke/prep/scene/AD1030_jitesh_prep_v0001.nk"
        from flow_dcc import plates
        assert plates.renders_dir() == shot + "/nuke/prep/renders"
    finally:
        os.environ.update(FLOW_STEP="Anim", FLOW_SOFTWARE="maya")


def test_the_launch_dialog_lists_a_departments_files_and_answers():
    from PySide6 import QtCore, QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    files = {"comp": [{"path": "/c/a_v0002.nk", "name": "a_v0002.nk",
                       "version": 2, "user": "rahul", "mtime": 100}]}
    seen = []

    def press(label, department=None):
        def go():
            dialog = next(w for w in app.topLevelWidgets()
                          if isinstance(w, QtWidgets.QDialog) and w.isVisible())
            boxes = dialog.findChildren(QtWidgets.QComboBox)
            if department:
                boxes[0].setCurrentText(department)
            buttons = {b.text(): b for b in
                       dialog.findChildren(QtWidgets.QPushButton)}
            seen.append((boxes[1].count(), buttons["Open"].isEnabled()))
            buttons[label].click()
        QtCore.QTimer.singleShot(0, go)

    depts = ["roto", "comp"]
    press("Open")
    assert picker.ask_start(depts, "comp", lambda d: files.get(d, [])) == \
        ("open", "comp", "/c/a_v0002.nk")
    press("New", department="roto")
    assert picker.ask_start(depts, "comp", lambda d: files.get(d, [])) == \
        ("new", "roto", None)
    assert seen == [(1, True), (0, False)]   # roto is empty: only New
    press("Cancel")
    assert picker.ask_start(depts, "comp", lambda d: []) is None


@_with_shot
def test_roto_files_go_in_each_artists_own_folder(shot, work):
    roto = shot + "/nuke/roto/scene"
    os.environ.update(FLOW_DEPARTMENT="roto", FLOW_SOFTWARE="nuke")
    try:
        _touch(roto + "/rahul", "AD1030_rahul_roto_v0002.nk", 200)
        _touch(roto, "AD1030_jitesh_roto_v0001.nk", 100)      # before folders
        assert paths.work_dir() == roto + "/jitesh"
        assert [(f["version"], f["user"]) for f in paths.task_files()] == \
            [(2, "rahul"), (1, "jitesh")]
        assert versioning.next_scene_path() == \
            roto + "/jitesh/AD1030_jitesh_roto_v0002.nk"
        os.environ["FLOW_SOFTWARE"] = "silhouette"        # same folder
        assert paths.work_dir() == roto + "/jitesh"
        assert paths.scene_name(3) == "AD1030_jitesh_roto_v0003.sfx"
    finally:
        os.environ.pop("FLOW_DEPARTMENT")
        os.environ["FLOW_SOFTWARE"] = "maya"
