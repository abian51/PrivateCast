"""Windows input and per-room remote-control policy."""

import ctypes
import hashlib
import hmac
import math
import os
import secrets
from collections import deque
from ctypes import wintypes


class RemoteControl:
    def __init__(self):
        self.available = os.name == "nt"
        self.requests = False
        self.account = ""
        self.secret = None
        self.salt = secrets.token_bytes(16)
        self.failed = deque()
        self.until = 0.0
        self.incidents = 0
        self.owner = None
        self.pending = {}
        self.screen = False
        self.last_move = -math.inf
        self.last_wheel = -math.inf
        self.actions = deque()

    def configure(self, requests, account, password):
        self.requests = requests is True
        self.account = account
        self.secret = (
            hashlib.pbkdf2_hmac("sha256", password.encode(), self.salt, 250_000)
            if account and password else None
        )
        self.owner = None
        self.pending.clear()

    def grant(self, guest):
        self.owner = guest
        self.pending.clear()
        self.actions.clear()
        self.last_move = -math.inf
        self.last_wheel = -math.inf

    def release(self, guest):
        pending = self.pending.pop(guest, None)
        if self.owner == guest:
            self.owner = None
            return True
        return pending is not None

    def reset_protection(self):
        self.incidents = 0
        self.until = 0.0
        self.failed.clear()
        self.configure(False, "", "")

    def authenticate(self, account, password, now):
        if self.incidents >= 2 or now < self.until:
            return False
        while self.failed and now - self.failed[0] >= 60:
            self.failed.popleft()
        valid = False
        if isinstance(account, str) and isinstance(password, str) and len(account) <= 64 and len(password) <= 128:
            try:
                digest = hashlib.pbkdf2_hmac("sha256", password.encode(), self.salt, 250_000)
                valid = hmac.compare_digest(account.encode(), self.account.encode())
                valid = hmac.compare_digest(digest, self.secret or b"") and valid
            except UnicodeEncodeError:
                pass
        if valid:
            return True
        self.failed.append(now)
        if len(self.failed) >= 3:
            self.incidents += 1
            self.until = now + 900
            self.failed.clear()
            self.owner = None
            self.pending.clear()
        return False

    @staticmethod
    def single_screen():
        return os.name == "nt" and ctypes.windll.user32.GetSystemMetrics(80) == 1

    def input(self, message, now):
        if not self.single_screen() or ctypes.windll.user32.GetAsyncKeyState(0x7B) & 0x8000:
            return False
        action = message.get("action")
        if action == "move":
            if now - self.last_move < 1 / 40:
                return True
            self.last_move = now
        elif action == "wheel":
            if now - self.last_wheel < 1 / 30:
                return True
            self.last_wheel = now
        elif action in ("click", "key"):
            while self.actions and now - self.actions[0] >= 1:
                self.actions.popleft()
            if len(self.actions) >= 30:
                return False
            self.actions.append(now)
        else:
            return True
        return apply_input(action, message) is not False


class MouseInput(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG), ("data", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class KeyInput(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class InputData(ctypes.Union):
    _fields_ = [("mouse", MouseInput), ("key", KeyInput)]


class Input(ctypes.Structure):
    _fields_ = [("kind", wintypes.DWORD), ("data", InputData)]


NAVIGATION_KEYS = {
    "Backspace": 8, "Tab": 9, "Enter": 13, "PageUp": 33, "PageDown": 34,
    "End": 35, "Home": 36, "ArrowLeft": 37, "ArrowUp": 38,
    "ArrowRight": 39, "ArrowDown": 40, "Delete": 46,
}


def apply_input(action, message):
    def mouse(flags, data=0, x=0, y=0):
        return Input(0, InputData(mouse=MouseInput(x, y, data, flags, 0, 0)))

    def key(vk, scan, flags):
        return Input(1, InputData(key=KeyInput(vk, scan, flags, 0, 0)))

    if action == "key":
        value = message.get("key")
        if not isinstance(value, str):
            return
        vk = NAVIGATION_KEYS.get(value)
        if vk:
            flags = 1 if 33 <= vk <= 46 else 0
            events = [key(vk, 0, flags), key(vk, 0, flags | 2)]
        elif len(value) == 1 and value.isprintable():
            binary = value.encode("utf-16-le")
            events = []
            for index in range(0, len(binary), 2):
                scan = int.from_bytes(binary[index:index + 2], "little")
                events.extend([key(0, scan, 4), key(0, scan, 6)])
        else:
            return
    elif action in ("move", "click", "wheel"):
        x, y = message.get("x"), message.get("y")
        if any(type(n) not in (int, float) or not 0 <= n <= 1 for n in (x, y)):
            return
        events = [mouse(0x8001, x=round(x * 65535), y=round(y * 65535))]
        if action == "click":
            button = message.get("button")
            if type(button) is not int or button not in (0, 1, 2):
                return
            flag = (2, 32, 8)[button]
            events.extend([mouse(flag), mouse(flag << 1)])
        if action == "wheel":
            delta = message.get("delta")
            if type(delta) not in (int, float) or not -1 <= delta <= 1 or not math.isfinite(delta):
                return
            events.append(mouse(0x800, 120 if delta < 0 else -120))
    else:
        return
    batch = (Input * len(events))(*events)
    return ctypes.windll.user32.SendInput(len(batch), batch, ctypes.sizeof(Input)) == len(batch)
