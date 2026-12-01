#!/usr/bin/env python3
"""Stand-in polkit-agent-helper-1 for isolated tests (never logs secrets)."""
import json
import os
import sys
import time


def _log(event):
    path = os.environ.get("FAKE_HELPER_LOG")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(event) + "\n")


def main():
    username = sys.argv[1] if len(sys.argv) > 1 else ""
    cookie = sys.stdin.readline().rstrip("\r\n")
    mode = os.environ.get("FAKE_HELPER_MODE", "password")
    expected = os.environ.get("FAKE_HELPER_SECRET", "correct-horse")
    _log({"op": "start", "username": username, "cookie": cookie, "mode": mode})

    if mode == "hang":
        time.sleep(30)
        return 1

    if mode == "echo_on_first":
        sys.stdout.write("PAM_TEXT_INFO Enter your verification code.\n")
        sys.stdout.write("PAM_PROMPT_ECHO_ON Verification code:\n")
        sys.stdout.flush()
        code = sys.stdin.readline().rstrip("\r\n")
        if code == "123456":
            sys.stdout.write("SUCCESS\n")
            sys.stdout.flush()
            return 0
        sys.stdout.write("PAM_ERROR_MSG Invalid verification code.\nFAILURE\n")
        sys.stdout.flush()
        return 1

    sys.stdout.write("PAM_PROMPT_ECHO_OFF Password:\n")
    sys.stdout.flush()
    pw = sys.stdin.readline().rstrip("\r\n")
    ok = pw == expected
    del pw

    if mode == "2fa" and ok:
        sys.stdout.write("PAM_PROMPT_ECHO_ON One-time token:\n")
        sys.stdout.flush()
        otp = sys.stdin.readline().rstrip("\r\n")
        if otp == "654321":
            sys.stdout.write("SUCCESS\n")
            sys.stdout.flush()
            return 0
        sys.stdout.write("PAM_ERROR_MSG Invalid one-time token.\nFAILURE\n")
        sys.stdout.flush()
        return 1

    if ok:
        _log({"op": "result", "ok": True})
        sys.stdout.write("SUCCESS\n")
        sys.stdout.flush()
        return 0

    _log({"op": "result", "ok": False})
    sys.stdout.write("PAM_ERROR_MSG Authentication failure.\nFAILURE\n")
    sys.stdout.flush()
    return 1


if __name__ == "__main__":
    sys.exit(main())
