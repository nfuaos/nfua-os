"""The ONE checked path of a settings change from outside the window's pages (`--set`, the
window's command socket): the target is checked and its drive remembered, the schedule keys
need the gate and make the timer follow."""
from . import runner, safety, schedule, settings


def write_many(vals):
    vals = dict(vals)
    if any(k in vals for k in settings.SCHEDULE_KEYS + ("target", "kind")):
        why = safety.gate()
        if why:
            raise ValueError(why)
    if "target" in vals:
        try:
            runner.set_target(vals.pop("target"))
        except safety.Refused as e:
            raise ValueError(str(e))
    if vals.get("kind") == "encrypted":
        from . import repo
        if not repo.restic_bin():
            raise ValueError(repo.MISSING_RESTIC)
        target, why = runner.where(dict(settings.load(), **vals))
        if not target:
            raise ValueError("choose where to save backups first (%s)" % why)
        try:
            repo.ResticRepo(settings.load(), target).password()
        except repo.NeedPassword:
            raise ValueError("set the password of the encrypted backup first (nfua-backup --set-password)")
        except Exception as e:
            raise ValueError(str(e))
    if vals:
        settings.save(vals)
    if any(k in vals for k in settings.SCHEDULE_KEYS):
        err = schedule.sync(settings.load())
        if err:
            raise ValueError("saved, but the timer: %s" % err)
