"""What the menu actions actually do, written once for every host.

Each function takes the adapter module and calls back into the handful of
things that are genuinely host-specific: save_scene(), open_scene(),
current_scene(), message(), confirm(), and ask_path() -- plus pick_file()
for a host with no Qt to show picker.ask().
"""

import functools
import os
import sys
import time

from . import MENU_NAME
from .. import (context, deadline, lock, paths, picker, plates, publish,
                shotgrid, usd, version_publish, versioning)


def save(adapter):
    """Save over the open scene, or fall through to Version Up if unsaved.

    Saving an untitled scene has no obvious destination, and silently picking
    one is how work ends up outside the pipeline -- so route it to the action
    that does know where scenes go.
    """
    current = adapter.current_scene()
    if not current:
        adapter.message(
            "This scene has never been saved, so Flow does not know which "
            "file to save over. Using Version Up instead.")
        return version_up(adapter)

    if not opening(adapter, current):     # opened behind Flow's back
        return None
    try:
        adapter.save_scene(current)
    except Exception as e:
        adapter.message("Save failed: {0}".format(e))
        return None

    adapter.message("Saved {0}".format(current))
    return current


def save_as(adapter):
    """Save to a path the artist picks, pre-filled with the correct name.

    The dialog opens on the task's work folder with the next pipeline name
    already in it, so the convention is what an artist gets by pressing
    Enter -- Save As is for the exception, not for naming.
    """
    start = paths.work_dir() or os.path.expanduser("~")
    try:
        suggested = os.path.basename(versioning.next_scene_path())
    except ValueError:
        suggested = ""                  # no task: let the host decide

    path = adapter.ask_path(start, paths.extension(), suggested)
    if not path:
        return None                     # cancelled

    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)

    if not claim(adapter, path):          # saving over someone's open file
        return None
    try:
        adapter.save_scene(path)
    except Exception as e:
        lock.release(path)
        adapter.message("Save As failed: {0}".format(e))
        return None
    lock.keep_only(path)

    if not _under(path, paths.work_root()):
        adapter.message(
            "Saved {0}\n\nNote: this is outside the task's work folder, so "
            "Flow will not count it when working out the next version."
            .format(path))
    else:
        adapter.message("Saved {0}".format(path))
    return path


def version_up(adapter):
    """Save the open scene as the next version in the task's work folder."""
    try:
        path = publish.save_next_version(adapter)
    except ValueError as e:                  # launched without a task
        adapter.message(str(e))
        return None
    except Exception as e:
        adapter.message("Version Up failed: {0}".format(e))
        return None

    adapter.message("Saved {0}".format(path))
    return path


def publish_scene(adapter):
    """Confirm the destination, then run the publish pipeline."""
    try:
        work_path, publish_path, version = publish.prepare()
    except publish.PublishError as e:
        adapter.message(str(e))
        return None

    ctx = context.get()
    if not adapter.confirm(
            "Publish v{0:03d} of {1} / {2}?\n\n"
            "Work file   {3}\nPublish     {4}\n\n"
            "The scene will be saved first."
            .format(version, ctx.entity_name, ctx.task_name,
                    work_path, publish_path)):
        return None

    try:
        result = publish.publish(adapter)
    except publish.PublishError as e:
        adapter.message(str(e))
        return None
    except Exception as e:
        adapter.message("Publish failed: {0}".format(e))
        return None

    adapter.message(result.summary())
    return result


def publish_render(adapter, render_pass=""):
    """Publish the open scene's render: no questions asked (Nuke, Silhouette).

    The scene that rendered (its workfile/ copy) goes to the publish folder
    and ShotGrid; roto also copies <name>/ to elements/roto/. The movie, the
    Version, its upload and the mail happen in a background process, so the
    artist keeps working. A scene with no render is not published: a Version
    without frames has nothing to review.

    render_pass ("mb", "nmb": Silhouette) publishes the <name>_<pass> render
    as its own Version. The scene is published with the first pass; the
    second only adds its frames and Version.

    The adapter supplies current_scene(), is_modified(), save_scene(),
    message(), publish_runner() and MOVIE_TOOL.
    """
    ctx = context.get()
    scene = adapter.current_scene()
    if not scene or not ctx.has_task:
        return adapter.message("Open a scene from Flow on a task, render it, "
                               "then Publish.")
    try:
        publish.validate(ctx)
        if adapter.is_modified():
            adapter.save_scene(scene)
        name = os.path.splitext(os.path.basename(scene))[0]
        suffix = "_" + render_pass if render_pass else ""
        render_name = name + suffix
        folder = os.path.dirname(plates.write_path(ctx, scene, suffix))
        frames = plates.find_plate(folder)
        if not frames or frames["first"] is None:
            return adapter.message("{0} has no render yet. Render it to\n{1}"
                                   "\nthen Publish.".format(render_name,
                                                            folder))
        target = paths.publish_for(scene, ctx)
        published = os.path.exists(target)
        if published and not render_pass:
            return adapter.message(
                "{0} is already published:\n{1}\n\nVersion Up, render and "
                "publish again.".format(name, target))
        workfile = plates.workfile_for(frames["path"], scene)
        if workfile and not published:
            plates.copy_scene(scene, workfile)
        # Roto: the whole <name>/ folder goes to elements/roto/ as well.
        copied = plates.publish_copy(os.path.dirname(os.path.dirname(
            folder)), ctx, render_name if render_pass else None)
        if copied:
            frames = plates.find_plate(
                copied + "/" + plates.FOR_APPROVAL + "/" + render_name)
        result = None if published else \
            publish.publish_file(workfile or scene, ctx)
        job = version_publish.entry(render_name, frames["path"],
                                    frames["first"], frames["last"], ctx)
        process = version_publish.start(job, adapter.publish_runner(),
                                        adapter.MOVIE_TOOL)
    except publish.PublishError as e:
        return adapter.message(str(e))
    except Exception as e:
        return adapter.message("Publish failed: {0}".format(e))
    watch_publish(adapter, job, process)
    adapter.message(
        "Publishing {0}.\n\nThe scene is published{1}. The movie is being "
        "made and uploaded to ShotGrid in the background: keep working. A "
        "mail goes to {2} when it is done.".format(
            render_name, " already" if result is None else
            "" if result.registered else
            " on disk (not in ShotGrid: {0})".format(
                result.registration_error), job["email"] or "you"))
    return job


_watching = []                  # a QTimer nobody holds is collected


def watch_publish(adapter, job, process, every=5000):
    """Tell the artist how the background publish ended."""
    try:
        from PySide6.QtCore import QTimer
    except ImportError:
        from PySide2.QtCore import QTimer
    timer = QTimer()
    timer.setInterval(every)

    def check():
        if process.poll() is None:
            return
        timer.stop()
        _watching.remove(timer)
        if not os.path.isfile(job["_file"]):
            return adapter.message("{0} is published to ShotGrid.".format(
                job["name"]))
        failed = version_publish.load(job["_file"])
        adapter.message(
            "Publishing {0} stopped at {1}\n\nWhat is done stays done. Use "
            "{2} > Retry Pending Publishes to finish it.\nLog: {3}".format(
                job["name"], failed.get("error") or "an unknown step",
                MENU_NAME, os.path.splitext(job["_file"])[0] + ".log"))

    timer.timeout.connect(check)
    _watching.append(timer)
    timer.start()


# -- idle script lock (flow_dcc/lock.py) ------------------------------------

_idle = {"active": 0.0, "released": None, "told": None}


def watch_idle(adapter, every=60000):
    """Keep the open scene's lock fresh while the artist works; give it up
    after lock.IDLE_MINUTES without a key or a click, so a lead can open the
    scene (the host's own autosave holds what was not saved). Nuke and
    Silhouette: any host with a QApplication."""
    try:
        from PySide6.QtCore import QEvent, QObject, QTimer
        from PySide6.QtWidgets import QApplication
    except ImportError:
        from PySide2.QtCore import QEvent, QObject, QTimer
        from PySide2.QtWidgets import QApplication
    kinds = (QEvent.KeyPress, QEvent.MouseButtonPress, QEvent.Wheel)

    class Activity(QObject):
        def eventFilter(self, obj, event):
            if event.type() in kinds:
                _idle["active"] = time.time()
            return False

    _idle["active"] = time.time()
    watcher = Activity()
    QApplication.instance().installEventFilter(watcher)
    timer = QTimer()
    timer.timeout.connect(lambda: idle_tick(adapter, time.time()))
    _watching.extend([watcher, timer])          # kept alive
    timer.start(every)


def idle_tick(adapter, now):
    """Once a minute: give the lock up when idle, refresh it when in use,
    and take it back -- or warn -- when the artist returns."""
    path = adapter.current_scene()
    if not path:
        return
    idle = now - _idle["active"] > lock.IDLE_MINUTES * 60
    if idle:
        if _idle["released"] != path:
            lock.release(path)
            _idle["released"] = path
            sys.stdout.write("Flow: idle {0} min: gave up the lock on {1}\n"
                             .format(lock.IDLE_MINUTES, path))
        return
    if lock.touch(path):
        return
    # Back from idle, or a reviewer took the file: take it back if free.
    info = lock.holder(path)
    if info is None:
        try:
            lock.take(path)
            lock.keep_only(path)
            _idle["released"] = None
            return
        except Exception:
            info = lock.holder(path) or {}
    if _idle["told"] != (path, info.get("user")):
        _idle["told"] = (path, info.get("user"))
        adapter.message("{0} was opened by {1} while you were away.\n\nDo "
                        "not save over it: Save As a new version to keep "
                        "your changes.".format(os.path.basename(path),
                                               lock.describe(info)))


def retry_publishes(adapter, quiet=False):
    """Restart this machine's publishes whose worker failed or died. A job
    runs the way it was started; one from before that was recorded runs the
    way this DCC would start it."""
    jobs = [j for j in version_publish.pending()
            if version_publish.stalled(j)]
    for job in jobs:
        job["error"] = ""
        runner = None if job.get("runner") else adapter.publish_runner()
        watch_publish(adapter, job, version_publish.start(
            job, runner, adapter.MOVIE_TOOL))
    if jobs or not quiet:
        adapter.message("{0} publish(es) restarted in the background.".format(
            len(jobs)) if jobs else "No publishes are waiting.")
    return jobs


def submit_to_deadline(adapter):
    """Save the scene, confirm the job, hand it to the farm.

    The save is not optional and not a version up: the farm renders the file
    that is on disk, so submitting without saving queues yesterday's scene --
    the one bug in a submitter that costs a whole farm night. An unsaved scene
    has no file to save over, so that case routes to Version Up as Save does.
    """
    current = adapter.current_scene()
    if not current:
        if not version_up(adapter):
            return None
    else:
        try:
            adapter.save_scene(current)
        except Exception as e:
            adapter.message("Could not save before submitting: {0}".format(e))
            return None

    try:
        plugin_name, scene = deadline.validate(adapter)
        frames = deadline.frames(adapter)
    except deadline.DeadlineError as e:
        adapter.message(str(e))
        return None

    ctx = context.get()
    if not adapter.confirm(
            "Submit {0} to Deadline?\n\n"
            "Plugin      {1}\nFrames      {2}\nPool        {3}\n"
            "Scene       {4}"
            .format(ctx.task_name or "this scene", plugin_name, frames,
                    deadline.POOL, scene)):
        return None

    try:
        job = deadline.submit(adapter)
    except deadline.DeadlineError as e:
        adapter.message(str(e))
        return None
    except Exception as e:
        adapter.message("Submit to Deadline failed: {0}".format(e))
        return None

    adapter.message(job.summary())
    return job


def load_file(adapter):
    """Pick one of the task's work files -- any artist's -- and open it."""
    files = paths.task_files()
    if not files:
        adapter.message(
            "No work files for this task yet in\n{0}".format(
                paths.work_dir() or "(launched without a task)"))
        return None

    pick = getattr(adapter, "pick_file", None)
    if pick is None:
        try:
            path = picker.ask(files)
        except ImportError:
            adapter.message("No Qt in this host to show the file list.")
            return None
    else:
        path = pick(files)        # may answer later, through open_path()
    if not path:
        return None
    return open_path(adapter, path)


def open_path(adapter, path):
    """Lock path, then open it. Nothing is opened that someone else has."""
    if not claim(adapter, path):
        return None
    try:
        opened = adapter.open_scene(path)
    except Exception as e:
        adapter.message("Could not open {0}: {1}".format(path, e))
        opened = None
    if opened:
        lock.keep_only(path)
        return offer_own_copy(adapter, opened)
    lock.release(path)            # cancelled: the old scene is still open
    return opened


def offer_own_copy(adapter, path):
    """Another artist's file was opened: offer to save it as this artist's
    next version, so the file and the renders from it carry who is working
    on it now. Returns the scene that is open afterwards.

    Asked once per file a session opens -- a host that reports the same
    open twice (Flow's open, then the host's own load callback) asks once.
    """
    name = os.path.basename(path or "")
    if not name or getattr(adapter, "_flow_offered", None) == path:
        return path
    adapter._flow_offered = path
    owner = next((f["user"] for f in paths.task_files()
                  if f["name"] == name), None)
    if not owner or owner.lower() in \
            set(n.lower() for n in context.my_names(context.get())):
        return path
    try:
        target = os.path.basename(versioning.next_scene_path())
    except ValueError:
        return path
    if not adapter.confirm(
            "{0} is {1}'s file.\n\nSave a copy as yours ({2}), so the file "
            "and its renders carry your name?".format(name, owner, target)):
        return path
    return version_up(adapter) or path


def claim(adapter, path):
    """Lock path for this session before it is opened or saved over.

    False, after telling the artist who has it, when someone else does. The
    artist's own lock from another workstation is offered for takeover --
    that is nearly always a session that crashed or was left behind.
    """
    info = lock.holder(path)
    force = False
    if info and info.get("user") == lock.me()["user"]:
        if not adapter.confirm(
                "You already have {0} open on {1} since {2}.\n\nIf that "
                "session is gone (crashed, or the machine was switched off), "
                "take the file over?".format(os.path.basename(path),
                                             info.get("host"),
                                             info.get("time"))):
            return False
        force = True
    elif info and is_reviewer():
        if not adapter.confirm(
                "{0} is open by {1}.\n\nYou review this task: take the file "
                "over? Their Flow is told; anything they have not saved is "
                "only in their autosave.".format(os.path.basename(path),
                                                  lock.describe(info))):
            return False
        force = True
    elif info:
        adapter.message(
            "{0} is open by {1}.\n\nOnly one person can work in a file at a "
            "time. Ask them to close it, or open another version. After {2} "
            "idle minutes it is freed for you, and a reviewer on the task can "
            "take it over now.".format(
                os.path.basename(path), lock.describe(info),
                lock.IDLE_MINUTES))
        return False
    try:
        lock.take(path, force=force)
    except lock.Locked as e:
        adapter.message(str(e))
        return False
    except (OSError, IOError) as e:
        # A folder the lock cannot be written in must not stop the work.
        sys.stdout.write("Flow: could not lock {0}: {1}\n".format(path, e))
    return True


LEAD_FIELD = os.environ.get("FLOW_TASK_LEAD_FIELD", "task_reviewers")
_reviewer = {}                  # task id -> this artist reviews it


def is_reviewer(ctx=None):
    """Whether this artist reviews the launch task (its leads and
    supervisors). Asked of ShotGrid once per session; no answer is a no."""
    ctx = ctx or context.get()
    if not ctx.task_id:
        return False
    if ctx.task_id not in _reviewer:
        email = os.environ.get("FLOW_USER_EMAIL", "").lower()
        try:
            sg = shotgrid.connect()
            task = sg.find_one("Task", [["id", "is", ctx.task_id]],
                               [LEAD_FIELD]) or {}
            ids = [u["id"] for u in task.get(LEAD_FIELD) or []
                   if u.get("type") == "HumanUser"]
            users = sg.find("HumanUser", [["id", "in", ids]],
                            ["email"]) if ids else []
        except Exception as e:
            sys.stdout.write("Flow: reviewer check skipped: {0}\n".format(e))
            return False
        _reviewer[ctx.task_id] = bool(email) and email in [
            (u.get("email") or "").lower() for u in users]
    return _reviewer[ctx.task_id]


def opening(adapter, path):
    """Host callback for any open or save, Flow's or the host's own menu.

    Holds path and lets go of the previous file. False when someone else
    has it open, and the host then closes it again (or cancels the open).
    """
    if not path or not claim(adapter, path):
        return not path
    lock.keep_only(path)
    return True


def start(adapter):
    """At launch, on an untitled scene: open the artist's work, or begin it.

    An artist with files on the task gets their newest one opened as it is:
    no picker, no new version (Load File and Version Up stay on the menu).
    One with none gets their own empty v0001 saved into the work folder, so
    the first file is named and placed by the pipeline rather than by
    whoever saves first. Runs once per session, and never raises -- it is
    the first thing an artist sees.
    """
    if getattr(adapter, "_flow_started", False):
        return None
    adapter._flow_started = True
    ctx = context.get()
    try:
        current = adapter.current_scene()
        if current:                       # launched straight into a scene
            opening(adapter, current)
            return None
        if not ctx.has_task or not paths.work_dir(ctx):
            return None
        own = paths.artist_files(ctx)
        if own:
            return open_path(adapter, own[0]["path"])
        path = publish.save_next_version(adapter, ctx)
        sys.stdout.write("Flow: created {0}\n".format(path))
        return path
    except Exception as e:
        sys.stdout.write("Flow: startup skipped: {0}\n".format(e))
        return None


def discard_ok(adapter, path):
    """Ask before opening over unsaved changes. Defaults to Cancel."""
    return adapter.confirm(
        "The open scene has unsaved changes. Discard them and open\n"
        "{0}?".format(path))


def open_work_folder(adapter):
    return _open(adapter, paths.work_dir(), "work")


def open_publish_folder(adapter):
    return _open(adapter, paths.publish_dir(), "publish")


def show_context(adapter):
    """The Context panel: coordinates, then where the next save would land."""
    ctx = context.get()
    text = ctx.summary()
    try:
        text += "\n\nNext save   " + versioning.next_scene_path(ctx)
        text += "\nNext publish " + paths.publish_path(
            versioning.next_version(ctx), ctx)
    except ValueError:
        text += "\n\nNo task selected, so there is nowhere to save or publish."

    sys.stdout.write(text + "\n")
    adapter.message(text)
    return text


def task_panel(adapter):
    """The Task panel: status, versions and notes of this task (Qt hosts)."""
    from .. import task_panel as panel     # Qt is imported only when opened
    return panel.show(adapter)


# -- helpers --------------------------------------------------------------

def _open(adapter, folder, label):
    if not folder:
        adapter.message(
            "This session was launched without a task, so there is no {0} "
            "folder. Pick a task in Flow and relaunch.".format(label))
        return None
    if not os.path.isdir(folder):
        adapter.message("The {0} folder does not exist yet:\n{1}".format(
            label, folder))
        return None

    try:
        paths.reveal(folder)
    except (OSError, ValueError) as e:
        adapter.message("Could not open {0}: {1}".format(folder, e))
        return None
    return folder


def _under(path, folder):
    if not folder:
        return False
    return os.path.normpath(path).startswith(os.path.normpath(folder) + os.sep)


# -- wiring ---------------------------------------------------------------

# Menu attribute -> the function above it. ACTIONS names these; adapters get
# them from bind() rather than writing seven one-line wrappers each.
ACTION_FUNCS = {
    "action_load_file": load_file,
    "action_save": save,
    "action_save_as": save_as,
    "action_version_up": version_up,
    "action_publish": publish_scene,
    "action_submit": submit_to_deadline,
    "action_open_work_folder": open_work_folder,
    "action_open_publish_folder": open_publish_folder,
    "action_context": show_context,
    "action_task_panel": task_panel,
}


def bind(module):
    """Give an adapter module its action_* entry points.

    An action the adapter already defines is left alone: a host whose file
    dialog cannot answer synchronously (Blender) has to own its own Save As,
    and overwriting it here would silently undo that.
    """
    funcs = dict(ACTION_FUNCS)
    if hasattr(module, "export_usd"):
        funcs.update({
            "action_publish_usd": usd.action_publish_usd,
            "action_load_usd_stage": usd.action_load_usd_stage,
            "action_open_usd_folder": usd.action_open_usd_folder,
        })
    for name, func in funcs.items():
        if not hasattr(module, name):
            setattr(module, name, functools.partial(func, module))
    return module
