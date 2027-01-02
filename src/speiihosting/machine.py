"""A code for this computer, so that a ban still holds after the app was installed again.

Windows and Ubuntu give every installation an ID number. Only a code that is made from
it leaves the computer: nobody can turn the code back into the number, and no other app
can make the same code. Nothing else is read for it, such as serial numbers, the
computer's name or its network card.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import sys
from pathlib import Path

# systemd asks for a key that belongs to one app. Another key would give everybody
# another code and end every ban, so never change it.
KEY = b"SpeiiHosting computer code 1"
FILES = (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id"))


def system_id() -> str | None:
    """The ID number of this Windows or Linux, or None where there is none."""
    if sys.platform == "win32":
        import winreg

        try:
            access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
            place = r"SOFTWARE\Microsoft\Cryptography"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, place, 0, access) as key:
                return str(winreg.QueryValueEx(key, "MachineGuid")[0])
        except OSError:
            return None
    for path in FILES:
        try:
            return path.read_text(encoding="ascii").strip()
        except (OSError, ValueError):
            continue
    return None


def code(number: str | None) -> str | None:
    digits = re.sub(r"[-{}\s]", "", number or "").lower()
    # A system that is not set up yet has zeros or a word there.
    if not re.fullmatch(r"[0-9a-f]{32}", digits) or len(set(digits)) < 4:
        return None
    return hmac.new(KEY, digits.encode(), hashlib.sha256).hexdigest()[:16]


def machine_code() -> str | None:
    return code(system_id())
