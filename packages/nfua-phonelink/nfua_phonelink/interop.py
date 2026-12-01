"""Names of other people's products that the user must see to make Phone Link work.

The phone side is a third-party app. Its name is an interop identifier, not ours: every
user-visible mention goes through PHONE_APP_NAME (coordinator rule, 2026-11-20), never a literal
in a window title, menu or file name.
"""
PHONE_APP_NAME = "KDE Connect"
# Where the user finds it (shown in the pairing help; store names are interop identifiers too).
PHONE_APP_STORES = ("F-Droid", "Google Play", "App Store")

# X clipboard target that password managers set on secrets they copy (a cross-desktop convention
# despite its name): such clipboard content is never sent to a phone.
SECRET_CLIPBOARD_TARGET = "x-kde-passwordManagerHint"
