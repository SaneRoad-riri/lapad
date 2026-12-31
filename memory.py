"""The devices that may come back without a code, and the certificates they know this laptop by.

A device gets here only when the person at the laptop clicks Allow and remember. It then keeps a secret of 32 random
bytes, and this file keeps only the hash of it, so the file doesn't let anyone in. The certificates are in the file with
their private keys, because a remembered device accepts no others. On Windows the file is encrypted for this Windows
account. After the last device is forgotten, the certificates are gone from it too.
"""
import hashlib, hmac, json, os, secrets, sys, time

import secure

DAYS = 30          # how long a device that doesn't come back is remembered
MAX_DEVICES = 10   # the one that was away the longest makes room
KINDS = ("iPad", "iPhone", "Android phone", "Android tablet", "Computer")  # what a device may call itself
DAY = 24 * 3600


def locked(data, open_=False):
    """Encrypted by Windows so that only this account can read it, or the other way round."""
    if sys.platform != "win32":
        return data
    import ctypes
    from ctypes import wintypes as w

    class Blob(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("data", ctypes.c_void_p)]

    crypt, kernel = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32")
    kernel.LocalFree.argtypes = (ctypes.c_void_p,)
    job = crypt.CryptUnprotectData if open_ else crypt.CryptProtectData
    job.argtypes = (ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, w.DWORD,
                    ctypes.POINTER(Blob))
    job.restype = w.BOOL
    room, out = ctypes.create_string_buffer(data, len(data)), Blob()
    if not job(ctypes.byref(Blob(len(data), ctypes.addressof(room))), None, None, None, None, 0x1, ctypes.byref(out)):
        raise OSError("Windows could not protect the file")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree(out.data)


class Memory:
    def __init__(self, path):
        self.path, self.devices, self.certificates = path, [], []
        try:
            saved = json.loads(locked(path.read_bytes(), True))
            devices = [{"id": str(d["id"]), "hash": str(d["hash"]), "kind": str(d["kind"]), "place": str(d["place"]),
                        "added": float(d["added"]), "seen": float(d["seen"]), "ask": bool(d["ask"])} for d in saved["devices"]]
            self.certificates = [secure.Certificate(saved=c) for c in saved["certificates"]]
            self.devices = devices
        except (OSError, ValueError, KeyError, TypeError):
            self.certificates = []  # there is no file yet, or it is damaged or from another laptop
        self.tidy()

    def save(self):
        """Raises OSError if it can't, so that nothing is promised that won't work next time."""
        data = locked(json.dumps({"devices": self.devices, "certificates": [c.saved() for c in self.certificates]}).encode())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = self.path.with_suffix(".new")
        new.unlink(missing_ok=True)
        with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as file:
            file.write(data)
        os.replace(new, self.path)

    def try_save(self):
        try:
            self.save()
        except OSError:
            pass  # it still counts until LaPad is closed

    def tidy(self):
        """Drop who hasn't been here for too long, and with the last one also the certificates."""
        self.devices = [d for d in self.devices if time.time() - d["seen"] < DAYS * DAY]
        if not self.devices:
            self.certificates = []

    # the certificates. Each is used for a week, and the next ones are made early, so that a device can know them already
    def certificate(self):
        """The one to use now, or None if no device needs to know it. A day early, in case the clock was set back."""
        now = time.time()
        started = [c for c in self.certificates if c.made.timestamp() - DAY <= now < c.ends.timestamp()]
        return started[-1] if started and self.devices else None

    def plan(self, current):
        """Make sure there are certificates for as long as a device is remembered, starting with this one."""
        self.certificates = [current] + [c for c in self.certificates if c.made > current.made]
        while self.certificates[-1].made.timestamp() < time.time() + DAYS * DAY:
            self.certificates.append(self.certificates[-1].following())

    # the devices
    def find(self, given, place):
        """The device this secret belongs to. With Tailscale it must also come from the same Tailscale address."""
        self.tidy()
        name, _, word = given.partition(".")
        mark = hashlib.sha256(word.encode()).hexdigest()
        return next((d for d in self.devices if d["id"] == name and hmac.compare_digest(d["hash"], mark)
                     and d["place"] == place), None)

    def add(self, kind, place, certificate):
        """Remember a device. Gives it and the secret, which is told to the device once and not kept here."""
        name, word, now = secrets.token_hex(8), secrets.token_urlsafe(32), time.time()
        device = {"id": name, "hash": hashlib.sha256(word.encode()).hexdigest(), "kind": kind if kind in KINDS else "Device",
                  "place": place, "added": now, "seen": now, "ask": False}
        before = self.devices, self.certificates
        self.devices = sorted(self.devices, key=lambda d: d["seen"])[-MAX_DEVICES + 1:] + [device]
        try:
            if certificate:
                self.plan(certificate)
            self.save()
        except OSError:
            self.devices, self.certificates = before
            raise
        return device, f"{name}.{word}"

    def welcome(self, device, certificate):
        """It is here again, so its days start over."""
        device["seen"], device["ask"] = time.time(), False
        if certificate:
            self.plan(certificate)
        self.try_save()

    def ask_next(self, device):
        device["ask"] = True
        self.try_save()

    def forget(self, name=None):
        """One device, or all of them."""
        self.devices = [d for d in self.devices if name and d["id"] != name]
        self.tidy()
        self.save()
