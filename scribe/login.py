"""One-off sign-in of the spare Google account, through noVNC. It never shares your desktop, opens no debugging port and drives nothing: Chrome is
started plainly on the container's own display and you click through it in your browser."""
import select
import secrets
import string
import subprocess
import sys
import time
from pathlib import Path

from .config import clean_env
from .join import clear_profile_locks

CHROME = "google-chrome-stable"
VNC_PORT = 5900
WEB_PORT = 6080
PASSWORD_FILE = Path("/tmp/vnc-password")


def make_password(n=16):
    """A one-time password for this run only. (VNC itself reads only its first 8 characters.)"""
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(max(n, 12)))


def commands(profile, password_file=PASSWORD_FILE, display=":99"):
    """The three processes, as argument lists. The password is only ever in the file named here."""
    return {
        "vnc": ["x11vnc", "-display", display, "-localhost", "-rfbport", str(VNC_PORT), "-passwdfile", str(password_file),
                "-forever", "-shared", "-quiet"],
        "web": ["websockify", "--web", "/usr/share/novnc", str(WEB_PORT), f"127.0.0.1:{VNC_PORT}"],
        "chrome": [CHROME, f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
                   "--password-store=basic", "--window-size=1280,800", "https://accounts.google.com/"],
    }


def run(cfg):
    password = make_password()
    PASSWORD_FILE.write_text(password + "\n")
    PASSWORD_FILE.chmod(0o600)
    cmds = commands(cfg.profile)
    procs = []
    try:
        for key in ("vnc", "web", "chrome"):
            procs.append(subprocess.Popen(cmds[key], env=clean_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            time.sleep(1)
        print("Sign the spare Google account in once.\n"
              f"  1. On your own computer open http://127.0.0.1:{WEB_PORT}/vnc.html?autoconnect=1&resize=scale\n"
              f"  2. When asked for a password, type: {password}\n"
              "  3. Sign in to the spare account in the Chrome window you see.\n"
              "  4. Set the account's name to something that says it is recording, for example 'Scribe (recording)':\n"
              "     myaccount.google.com, Personal info, Name. Scribe refuses to join under any other name.\n"
              "  5. Come back here and press Enter (or close Chrome).", flush=True)
        while procs[-1].poll() is None:
            if select.select([sys.stdin], [], [], 1)[0]:
                if sys.stdin.readline():
                    break
                time.sleep(1)  # no keyboard attached: wait for Chrome to close
    finally:
        for p in reversed(procs):
            p.terminate()
        for p in procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        PASSWORD_FILE.unlink(missing_ok=True)
        clear_profile_locks(cfg.profile)
    print("Done. The sign-in is saved in the scribe-profile volume.")
    return 0
