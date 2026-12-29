"""One password for the whole site. It lives in site-password.txt, where it can be changed."""
import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque

HERE = os.path.dirname(os.path.abspath(__file__))
PASSWORD_FILE = os.path.join(HERE, "site-password.txt")
SESSION_KEY_FILE = os.path.join(HERE, "session-key")

WORDS = ("robin finch wren heron crane eagle raven swift egret goose stork quail dove hawk owl "
         "jay lark swan duck gull tern crow kite ibis loon rook teal martin siskin pipit "
         "feather nest wing perch seed berry maple cedar willow meadow river cloud sunny "
         "winter spring golden silver little happy quiet early gentle").split()

# Slows down guessing: wrong attempts allowed per address, and by everyone together
WINDOW_SECONDS = 15 * 60
MAX_PER_ADDRESS = 10
MAX_TOTAL = 60


def _write_private(path, text):
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(text)


def _read(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""


def site_password():
    """The current password. A new one is made up if there is none."""
    password = _read(PASSWORD_FILE)
    if not password:
        words = "-".join(secrets.choice(WORDS) for _ in range(3))
        password = f"{words}-{secrets.randbelow(90) + 10}"
        _write_private(PASSWORD_FILE, password + "\n")
        print(f"The password for the website is: {password}  (saved in {PASSWORD_FILE})", flush=True)
    return password


def session_key():
    key = _read(SESSION_KEY_FILE)
    if not key:
        key = secrets.token_hex(32)
        _write_private(SESSION_KEY_FILE, key)
    return key


def password_mark():
    """Stored in the login cookie, so changing the password logs everyone out."""
    return hmac.new(session_key().encode(), site_password().encode(), hashlib.sha256).hexdigest()


class Guard:
    def __init__(self):
        self.failures = defaultdict(deque)

    def _recent(self, name):
        times = self.failures[name]
        while times and time.time() - times[0] > WINDOW_SECONDS:
            times.popleft()
        if not times:
            del self.failures[name]
        return len(times)

    def blocked(self, address):
        return self._recent(address) >= MAX_PER_ADDRESS or self._recent("everyone") >= MAX_TOTAL

    def check(self, address, password):
        if hmac.compare_digest(password.strip().encode(), site_password().encode()):
            self.failures.pop(address, None)
            return True
        for name in (address, "everyone"):
            self.failures[name].append(time.time())
        return False
