"""Accounts: Sign-in options (automatic sign-in through AccountsService; "Require sign-in" through the lock
screen's own settings)."""
import store
from model import Page, button, custom, header, link, note
from pages.common import app_link
from pages.personalisation import LOCK, L_LIVE


def your_info():
    def widget(win):
        import accountspage
        return accountspage.YourInfoWidget(win)
    return [custom("Your info", widget, key="accounts.yourinfo",
                   keywords="your info account picture photo name local account administrator manage my accounts")]


def other_users():
    def widget(win):
        import accountspage
        return accountspage.OtherUsersWidget(win)
    return [custom("Other users", widget, key="accounts.otherusers",
                   keywords="family other users add someone else account type administrator standard remove user")]


def _password():
    import accounts
    cmd = accounts.dialog_cmd("password")
    if not cmd:
        raise store.Missing("User Accounts is not installed")
    if not store.spawn(cmd):
        return "could not start nfua-accounts"
    return "Opened."


def signin_options():
    def widget(win):
        import signinpage
        return signinpage.AutoSigninWidget(win)
    items = fingerprint_items()
    if store.tool("nfua-accounts"):
        items += [header("Password"),
                  button("Change your account password", "Change", _password, key="signin.password",
                         keywords="password change sign in", desc="Opens User Accounts' password box (nfua-accounts).")]
    return items + [
        header("Automatic sign-in"),
        custom("Automatic sign-in", widget, key="signin.auto",
               keywords="automatic sign in autologin auto login skip login screen password bypass netplwiz "
                        "users must enter a user name and password"),
        header("Require sign-in"),
        LOCK.number("If you've been away, lock the PC after", (0, 720, 1), "idle_minutes", reload=L_LIVE,
                    suffix="minutes idle (0 = never)", key="signin.idle",
                    keywords="require sign in away idle lock timeout"),
        note("Win+L locks at once. The lock screen has no separate setting for waking from sleep.", key="signin.note"),
        link("Lock screen settings", lambda: ("page", "lockscreen"), key="signin.lockscreen",
             keywords="lock screen background clock"),
        header("Get started"),
        app_link("Run the setup again", "nfua-welcome", title="Welcome", key="signin.welcome",
                 desc="The first sign-in Welcome wizard: language, look, privacy and the apps to start with.",
                 keywords="welcome setup wizard get started first sign in run the setup again oobe"),
    ]


def fingerprint_items():
    """Fingerprint (optional): only where fprintd runs or can start AND has a reader (fingerprint.shown, checked when
    the page is shown, never while the page list is built); elsewhere the rows are hidden and the page is as before."""
    import fingerprint

    def widget(win):
        import fingerprintpage
        return fingerprintpage.FingerprintWidget(win)
    head = header("Fingerprint (optional)", "Sign in with a finger instead of typing your password, on screens that "
                  "support it.")
    head.shown_if, head.key = fingerprint.shown, "signin.fingerprint.header"
    return [
        head,
        custom("Fingerprint", widget, key="signin.fingerprint", shown_if=fingerprint.shown,
               keywords="fingerprint finger reader enroll add remove biometric sign in hello"),
        note(fingerprint.pam_line(), key="signin.fingerprint.pam", shown_if=fingerprint.shown),
    ]


PAGES = [
    Page("yourinfo", "Your info", 0xE77B, your_info, "your info account picture name administrator",
         aliases=("accounts",)),
    Page("otherusers", "Family & other users", 0xE716, other_users, "family other users add remove account type",
         aliases=("family-group", "other-users")),
    Page("signin", "Sign-in options", 0xE8D7, signin_options,
         "sign in options automatic sign in autologin password require sign in lock",
         aliases=("signinoptions", "sign-in-options")),
]
