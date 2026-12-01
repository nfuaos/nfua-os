"""What may be done to an account, and with which warning (no Qt). The full-control rule: hard
blocks only where the running session or the last way in would break; everything else is a
warning the user confirms, then polkit's prompt.

Every function returns a Verdict:
    ok       False = hard block (greyed, `reason` says why in plain words)
    level    "plain" | "confirm" (warning + Yes) | "red" (red warning + confirm) | "typed" (red + type the name)
    warning  the text of the warning (None for plain)
    typed    what must be typed for level "typed"
    helper   True when the action needs the stage 2 helper (io.github.nfuaos.Accounts1)
    target   [(name, uid)] the accounts a warning is about (uid None: a name that must still be free).
             At confirm time the window checks them against the CURRENT state (`target_problem`) and the
             change checks them again against its own fresh read (Changes.expect), so a background refresh
             (a rename, or a delete and a new account under the same name) can never swap the account the
             user typed the name of."""


import accounts as A


class Verdict:
    def __init__(self, ok=True, reason=None, level="plain", warning=None, typed=None, helper=False, target=None):
        self.ok = ok
        self.reason = reason
        self.level = level
        self.warning = warning
        self.typed = typed
        self.helper = helper
        self.target = list(target or [])

    def __bool__(self):
        # truthiness = allowed; test a returned block with `is not None`, never `if verdict:` for presence
        return self.ok

    def __repr__(self):
        return "Verdict(ok=%r, level=%r, reason=%r)" % (self.ok, self.level, self.reason)

    def to_json(self):
        return {"ok": self.ok, "reason": self.reason, "level": self.level, "warning": self.warning,
                "typed": self.typed, "helper": self.helper}


def block(reason):
    return Verdict(False, reason)


def target_of(user):
    """The identity a confirmation about USER is bound to: its name and user number."""
    return [(user.name, user.uid)]


def target_problem(state, target):
    """None when every (name, uid) of TARGET is still the same account in STATE (uid None: the name is
    still free), else why not, in words. Called at confirm time with the current state."""
    for name, uid in target or ():
        cur = state.user(name)
        if uid is None:
            if cur is not None:
                return ("An account called %s was created while this window was open. Nothing was changed."
                        % name)
            continue
        if cur is None:
            return ("The account %s was renamed or deleted while this window was open. Nothing was changed."
                    % name)
        if cur.uid != uid:
            return ("%s is no longer the account you confirmed: it now names a different account (user number "
                    "%s, before %s). Nothing was changed: check the account and try again." % (name, cur.uid, uid))
    return None


def confirm_problem(state, verdict, typed_text=None):
    """At confirm time: why the confirmation given for VERDICT does not hold for the current STATE, else
    None. The typed text must still be the name of the same account (its user number unchanged)."""
    why = target_problem(state, verdict.target)
    if why:
        return why
    if verdict.level == "typed" and typed_text is not None and typed_text.strip() != verdict.typed:
        return "Type %s to go ahead." % verdict.typed
    return None


HELPER_NEEDED = "needs the accounts helper (install.py)"
KEYRING_TEXT = ("Your keyring keeps its own password; the browsers' and apps' saved sign-ins are not affected. "
                "Use the new password the next time you sign in or unlock the PC.")


def last_admin(state, user):
    """True when `user` is the only administrator that can still approve a prompt."""
    usable = state.admins(usable=True)
    return user.usable_admin and len(usable) <= 1


def _session_block(user, what):
    if user.me:
        return block("You can't %s the account you are signed in with." % what)
    if user.signed_in:
        return block("Sign out of %s first. %s is signed in on this PC." % (user.display, user.display))
    return None


def delete(state, user, remove_files):
    b = _session_block(user, "delete")
    if b is not None:
        return b
    if user.system or not (A.UID_MIN <= user.uid <= A.UID_MAX):
        return block("Built-in and system accounts can't be deleted.")
    if last_admin(state, user):
        return block("%s is the only administrator of this PC. Make another account an administrator first."
                     % user.display)
    if remove_files:
        return Verdict(level="typed", typed=user.name, target=target_of(user), warning=(
            "Delete %s's account and all of %s's files?\n\nThe home folder %s and everything in it (documents, "
            "pictures, downloads, settings, saved passwords) will be deleted. This can't be undone."
            % (user.display, user.display, user.home)))
    return Verdict(target=target_of(user), level="red", warning=(
        "Delete %s's account but leave the folder %s on this PC?\n\nOnly an administrator can open that folder "
        "after the account is gone, and the next new account may get the same user number and with it "
        "access to those files." % (user.display, user.home)))


def keep_files(state, user, helper_installed):
    if not helper_installed:
        return Verdict(False, "Keeping files on your desktop " + HELPER_NEEDED + ".", helper=True)
    v = delete(state, user, True)
    if not v:
        return v
    return Verdict(target=target_of(user), level="confirm", helper=True, warning=(
        "%s's files will be copied to a new folder called \"%s's files\" on your desktop, then the account and "
        "its home folder will be deleted." % (user.display, user.display)))


def rename(state, user):
    b = _session_block(user, "rename")
    if b is not None:
        return b
    return Verdict(target=target_of(user), level="confirm", warning=(
        "The sign-in name changes, but the home folder stays %s and the personal group keeps its old name "
        "(the old profile folder is kept, nothing is moved)." % user.home))


def set_real_name(state, user):
    return Verdict()


def set_type(state, user, account_type):
    if account_type == (A.ADMINISTRATOR if user.admin else A.STANDARD):
        return Verdict()
    if account_type == A.STANDARD:
        if last_admin(state, user):
            return block("%s is the only administrator of this PC. Make another account an administrator first."
                         % user.display)
        if user.me:
            # generic: /etc/sudoers.d cannot be listed without root, and no file of one PC is named here
            extra = (" Sudo rules that name %s directly (in /etc/sudoers.d, for example) keep working; only the "
                     "group-based rights go." % user.name)
            return Verdict(level="typed", typed=user.name, target=target_of(user), warning=(
                "Make your own account a standard user?\n\nYou will no longer be able to approve administrator "
                "prompts (disks, firewall, services, accounts): they will ask for another administrator's "
                "password, and only that administrator can make you an administrator again.%s Applies fully at "
                "your next sign-in." % extra))
        return Verdict(target=target_of(user), level="confirm", warning=(
            "%s will no longer be able to approve administrator prompts or use sudo. Applies at %s's next "
            "sign-in." % (user.display, user.display)))
    return Verdict(level="typed", typed=user.name, target=target_of(user), warning=(
        "Make %s an administrator?\n\nAdministrators can change anything on this PC: they can run any command "
        "as root with sudo, approve every administrator prompt, read every file and change or delete other "
        "accounts, including yours." % user.display))


def set_locked(state, user, locked):
    if not locked:
        return Verdict()
    if user.me:
        return block("You can't disable the account you are signed in with: the lock screen could never be "
                     "unlocked again.")
    if last_admin(state, user):
        return block("%s is the only administrator of this PC and can't be disabled." % user.display)
    w = "%s won't be able to sign in until the account is enabled again." % user.display
    if user.signed_in:
        w += " %s is signed in now and can't unlock that session either." % user.display
    return Verdict(target=target_of(user), level="red", warning=w)


def force_change(state, user):
    """User must change password at next sign-in / password expires / account expires."""
    if user.me or user.autologin:
        return block("Not for %s: an expired password stops automatic sign-in, and changing it at the sign-in "
                     "screen would also change the keyring's password and break its automatic unlock."
                     % user.display)
    if last_admin(state, user):
        return block("%s is the only administrator of this PC." % user.display)
    return Verdict()


def must_change(state, user, helper_installed):
    v = force_change(state, user)
    if not v:
        return v
    if not helper_installed:
        return Verdict(False, "User must change password at next sign-in " + HELPER_NEEDED + ".", helper=True)
    return Verdict(helper=True)


def password(state, user, empty=False, admin_after=None):
    """Change / reset a password. Warning text for other accounts."""
    admin = user.admin if admin_after is None else admin_after
    if user.me:
        if empty:
            return Verdict(target=target_of(user), level="red", warning=(
                "Remove your password?\n\nAnyone at this PC can then sign in as you and unlock your screen, and "
                "sudo will run without a password. Your keyring keeps its own password; the browsers' and apps' "
                "saved sign-ins are not affected."))
        return Verdict(target=target_of(user), level="red", warning="Change your password?\n\n" + KEYRING_TEXT)
    text = ("You are resetting %s's password. %s's saved passwords (their keyring) stay locked with the old "
            "password; %s can unlock them once by typing the old one." % (user.display, user.display, user.display))
    if empty and admin:
        return Verdict(target=target_of(user),
                       level="red", warning=text + "\n\n%s is an administrator: without a password anyone at this "
                       "PC can sign in as %s and run anything as root." % (user.display, user.display))
    if empty:
        return Verdict(target=target_of(user),
                       level="confirm", warning=text + "\n\nWithout a password anyone at this PC can sign in as %s."
                       % user.display)
    return Verdict(target=target_of(user), level="confirm", warning=text)


def autologin(state, user, on):
    if on:
        return Verdict(target=target_of(user), level="red", warning=(
            "Sign in automatically as %s?\n\nAnyone who turns on this PC gets %s's desktop without a password. "
            "The lock screen still protects it after Win+L. The local app keyring also stays unlocked so "
            "browsers and apps don't prompt on every launch. Takes effect the next time the PC starts."
            % (user.display, user.display)))
    return Verdict(target=target_of(user), level="confirm", warning=(
        "Ask for a user name and password when this PC starts? Takes effect the next time the PC starts."))


def group_member(state, user, group, add, helper_installed):
    if not helper_installed:
        return Verdict(False, "Changing group membership " + HELPER_NEEDED + ".", helper=True)
    g = state.group(group)
    if g is None:
        return block("The group %s doesn't exist." % group)
    if g.name in A.ADMIN_GROUPS:
        v = set_type(state, user, A.ADMINISTRATOR if add else A.STANDARD)
        v.helper = True
        return v
    if not add and user.name in g.primary_of and user.name not in g.listed_members:
        return block("%s is %s's primary group and can't be removed here." % (g.name, user.display))
    note = " Changes to a user's group membership are not effective until the next time the user logs on."
    if add and g.name in A.POWERFUL_GROUPS:
        return Verdict(level="typed", typed=user.name, helper=True, target=target_of(user), warning=(
            "Add %s to %s?\n\n%s: members of this group have powers close to an administrator's.%s"
            % (user.display, g.name, g.description or g.name, note)))
    if not add:
        return Verdict(target=target_of(user),
                       level="confirm", helper=True, warning="Remove %s from %s?%s" % (user.display, g.name, note))
    return Verdict(helper=True, warning=note.strip())


def group_delete(state, group, helper_installed):
    if not helper_installed:
        return Verdict(False, "Deleting a group " + HELPER_NEEDED + ".", helper=True)
    g = state.group(group)
    if g is None:
        return block("The group %s doesn't exist." % group)
    if g.builtin:
        return block("Cannot perform this operation on built-in groups.")
    if g.primary_of:
        return block("%s is the primary group of %s and can't be deleted while that account exists."
                     % (g.name, ", ".join(g.primary_of)))
    return Verdict(level="confirm", helper=True, warning=(
        "Each group has a unique number that keeps its rights to files. Deleting %s can't be undone: a new group "
        "with the same name gets a new number. Delete %s?" % (g.name, g.name)))


def group_rename(state, group, helper_installed):
    if not helper_installed:
        return Verdict(False, "Renaming a group " + HELPER_NEEDED + ".", helper=True)
    g = state.group(group)
    if g is None:
        return block("The group %s doesn't exist." % group)
    if g.builtin:
        return block("Cannot perform this operation on built-in groups.")
    if g.personal:
        return block("%s is %s's personal group." % (g.name, g.primary_of[0]))
    return Verdict(helper=True)


def group_create(state, helper_installed):
    if not helper_installed:
        return Verdict(False, "Creating a group " + HELPER_NEEDED + ".", helper=True)
    return Verdict(helper=True)


def create(display, login, admin, empty_password):
    """The warning before Create Account."""
    if admin and empty_password:
        return Verdict(level="typed", typed=login, target=[(login, None)], warning=(
            "Create %s as an administrator without a password?\n\nAdministrators can change anything on this PC "
            "and run any command as root with sudo. Without a password, anyone at this PC can sign in as %s and "
            "do that." % (display, display)))
    if admin:
        return Verdict(level="typed", typed=login, target=[(login, None)], warning=(
            "Create %s as an administrator?\n\nAdministrators can change anything on this PC: they can run any "
            "command as root with sudo, approve every administrator prompt, read every file and change or delete "
            "other accounts, including yours." % display))
    return Verdict()
