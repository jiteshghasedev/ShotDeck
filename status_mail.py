"""Mail production when an artist changes a task's status in Flow.

Set in Flow to                        mails
config.PRODUCTION_MAIL_STATUSES       production: config.PRODUCTION_MAIL
  ("cmpt", "pkg")
config.REVIEW_RESULT_STATUSES         the task's artists (sg_assigned_to),
  ("nts", "iad", "fin")               less whoever set it

config.REVIEW_MAIL_STATUS ("prw") also asks the artist for a note, but the
mail to the leads comes from the SG daemon's sg_task_status_mail plugin
(vfx-ingest-pipeline), so a status set on the ShotGrid site mails too.

The mail carries the task and the artist's note. The SMTP side is the
pipeline's own services.mailer.send_email, imported from PIPELINE_ROOT the
way the ingest API does it, so there is one mailer and one set of SMTP_*
settings for the studio.

FLOW_MAIL_OFF=1 turns it off; FLOW_MAIL_REDIRECT=<addr> sends every mail to
that one address instead, for testing.
"""

import html
import os
import re
import smtplib  # noqa: F401 -- the frozen app must bundle it for the mailer
import sys

import applog
import config

log = applog.get()


def wants_mail(code):
    """Whether Flow asks the artist for a note when setting this status."""
    return code == config.REVIEW_MAIL_STATUS or \
        code in config.PRODUCTION_MAIL_STATUSES or \
        code in config.REVIEW_RESULT_STATUSES


def message(task, artist, email, note, old, new):
    """(subject, html body) for one status change."""
    entity = (task.get("entity") or {}).get("name") or ""
    name = task.get("content") or ""
    project = (task.get("project") or {}).get("name") or ""
    step = (task.get("step") or {}).get("name") or ""
    what = f"set to {new}"
    subject = f"[{project}] {entity} {name} {what} - {artist}"
    rows = [("Project", project), ("Shot / Asset", entity), ("Task", name),
            ("Step", step), ("Status", f"{old or '-'} -> {new}"),
            ("Changed by", f"{artist} <{email}>" if email else artist)]
    body = (
        "<p><b>{0}</b>: <b>{1}</b> {2}.</p><table>{3}</table>"
        "<p><b>Note</b></p><p>{4}</p>"
        '<p><a href="{5}">Open the task in ShotGrid</a></p>').format(
            html.escape(artist), html.escape(f"{entity} {name}".strip()),
            html.escape(what),
            "".join(f"<tr><td><b>{html.escape(k)}</b></td>"
                    f"<td>{html.escape(v)}</td></tr>" for k, v in rows if v),
            html.escape(note or "(no note)").replace("\n", "<br>"),
            config.entity_url("Task", task["id"]))
    return subject, body


def _artists(task, changer):
    """The task's artists' addresses from sg_assigned_to ("a@x, b@x"), less
    whoever made the change: an artist finishing their own task mails nobody.

    shortcut: addresses only; an owner field holding names or entity links
    mails nobody -- use the pipeline's task_mail.addresses if a site has one.
    """
    value = task.get(config.TASK_OWNER_FIELD)
    found = re.findall(r"[^@\s,;]+@[^@\s,;]+",
                       value if isinstance(value, str) else "")
    return [a for a in dict.fromkeys(f.lower() for f in found)
            if a != (changer or "").lower()]


def _to(sg, task, new, email=""):
    if new in config.PRODUCTION_MAIL_STATUSES:
        return list(config.PRODUCTION_MAIL), "FLOW_PRODUCTION_MAIL"
    if new in config.REVIEW_RESULT_STATUSES:
        return _artists(task, email), config.TASK_OWNER_FIELD
    return [], ""


def send(sg, task, artist, email, note, old, new):
    """Mail whoever this status is for. Returns who it went to; [] if nobody."""
    if os.environ.get("FLOW_MAIL_OFF") == "1":
        return []
    to, source = _to(sg, task, new, email)
    if not to:
        if source:
            log.info("nobody in %s; no mail for task %s going to %s",
                     source, task["id"], new)
        return []
    redirect = os.environ.get("FLOW_MAIL_REDIRECT")
    if redirect:
        log.info("mail for %s redirected to %s", to, redirect)
        to = [redirect]
    subject, body = message(task, artist, email, note, old, new)
    _send_email()(to, subject, body)
    log.info("%s mail for task %s sent to %s", new, task["id"], to)
    return to


def after_change(sg, task, artist, email, note, old, new):
    """Mail whoever acts next, once the status is saved. Flow desktop and the
    web app (FLOW_PROXY) both call this, so a change mails the same people
    wherever it was made.

    Never raises: a failed mail must not undo a saved status. Returns a line
    for the user.
    """
    if new == config.REVIEW_MAIL_STATUS:
        return "the leads are mailed by ShotGrid"
    try:
        to = send(sg, task, artist, email, note, old, new)
    except Exception as e:
        log.warning("%s mail for task %s failed: %s", new, task["id"], e)
        return f"mail failed: {e}"
    return f"mailed {', '.join(to)}" if to else "nobody to mail"


def _send_email():
    if config.PIPELINE_ROOT not in sys.path:
        sys.path.insert(0, config.PIPELINE_ROOT)
    from services.mailer import send_email    # pipeline's SMTP helper
    return send_email


def _reviewers(sg, task):
    """Addresses of the task's reviewers (config.TASK_LEAD_FIELD)."""
    found = sg.find_one("Task", [["id", "is", task["id"]]],
                        [config.TASK_LEAD_FIELD]) or {}
    ids = [u["id"] for u in found.get(config.TASK_LEAD_FIELD) or []
           if u.get("type") == "HumanUser"]
    if not ids:
        return []
    return [u["email"] for u in sg.find(
        "HumanUser", [["id", "in", ids]], ["email"]) if u.get("email")]


def after_publish(sg, task, version, artist, email):
    """Mail a Flow publish to the artist, the task's reviewers in cc (the
    same people a Nuke publish mails, flow_dcc.version_publish). No artist
    address: the reviewers are the To. Returns (to, cc); raises if the mail
    cannot go -- the caller reports it, the Version is already up."""
    if os.environ.get("FLOW_MAIL_OFF") == "1":
        return [], []
    to = [email] if email else []
    cc = [a for a in _reviewers(sg, task) if a not in to]
    if not to:
        to, cc = cc, []
    if not to:
        log.info("nobody to mail for Version %s", version["id"])
        return [], []
    redirect = os.environ.get("FLOW_MAIL_REDIRECT")
    if redirect:
        log.info("publish mail for %s cc %s redirected to %s", to, cc, redirect)
        to, cc = [redirect], []
    name = version.get("code") or str(version["id"])
    entity = (task.get("entity") or {}).get("name") or ""
    subject = f"Published {name} - {artist}"
    body = ("<p><b>{0}</b> published <b>{1}</b> ({2} {3}).</p>"
            '<p><a href="{4}">Open the Version in ShotGrid</a></p>').format(
                html.escape(artist), html.escape(name), html.escape(entity),
                html.escape(task.get("content") or ""),
                config.entity_url("Version", version["id"]))
    send = _send_email()
    try:
        send(to, subject, body, cc_addrs=cc)
    except TypeError:
        # ponytail: a pipeline mailer older than cc_addrs; drop once deployed.
        send(to + cc, subject, body)
    log.info("publish mail for Version %s sent to %s cc %s",
             version["id"], to, cc)
    return to, cc
