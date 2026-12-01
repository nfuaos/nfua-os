"""Stand-in PAM for tests: the REAL authproto_pam runs, but libpam_wrapper (cwrap, LD_PRELOAD)
loads the service `xfce4-screensaver` from a test folder, where pam_matrix checks a test password
file. Nothing under /etc is read for the service, no real password exists anywhere."""
import os
import pwd

TEST_PASSWORD = "Test-Pass-4711"
LIB = "/usr/lib/x86_64-linux-gnu/libpam_wrapper.so"
MATRIX = "/usr/lib/x86_64-linux-gnu/pam_wrapper/pam_matrix.so"
SERVICE = "xfce4-screensaver"


def setup(folder, password=TEST_PASSWORD):
    """Write the stand-in service + password file; returns the environment to add."""
    os.makedirs(folder, exist_ok=True)
    user = pwd.getpwuid(os.getuid()).pw_name
    passdb = os.path.join(folder, "passdb")
    with open(passdb, "w") as f:
        f.write("%s:%s:%s\n" % (user, password, SERVICE))
    svc = os.path.join(folder, "services")
    os.makedirs(svc, exist_ok=True)
    with open(os.path.join(svc, SERVICE), "w") as f:
        for kind in ("auth", "account", "password", "session"):
            f.write("%s required %s passdb=%s\n" % (kind, MATRIX, passdb))
    return {"LD_PRELOAD": LIB, "PAM_WRAPPER": "1", "PAM_WRAPPER_SERVICE_DIR": svc}
