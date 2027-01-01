"""LaPad: see your laptop on your iPad and control it with Apple Pencil.

Run:  python lapad.py
Then open the address it prints in Safari on the iPad (same Wi-Fi).
"""
import argparse, asyncio, hmac, io, ipaddress, json, math, os, queue, secrets, socket, struct, subprocess, sys, threading, time, unicodedata
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if sys.platform == "win32":  # real pixels, so taps land where you see them on scaled screens
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        ctypes.windll.user32.SetProcessDPIAware()

import mss
from aiohttp import WSMsgType, web
from PIL import Image
from pynput import keyboard, mouse

import secure, sound

VERSION = "2.0.0"  # tools/lapad.iss has it too
PAGE = Path(__file__).with_name("ipad.html")
ICON = Path(__file__).with_name("art") / "logo.png"
ASK_SECONDS = 30   # how long the laptop has to answer
MAX_WRONG = 5      # wrong codes before a new one is made
MAX_ROUNDS = 3     # new codes before the program gives up and closes
MAX_WAITING = 4    # devices that may be at the code screen at once
IDLE = 30 * 60     # seconds without a touch before the iPad is disconnected
AWAY = 30 * 60     # seconds in which an iPad that was let in may come back without a new code
IN_FLIGHT = 2      # frames sent but not drawn yet; low keeps the delay low

PRESSURE_CURVE = 0.6  # iPads report normal writing as a light press; below 1 makes lines stronger, 1 changes nothing

MAX_TEXT = 500     # letters, and also deletes, taken from one message

# The iPad can type text, press these keys, and press the buttons chosen on the laptop, and nothing else
K = keyboard.Key
KEYS = {"esc": K.esc, "enter": K.enter, "space": K.space, "tab": K.tab, "backspace": K.backspace,
        "up": K.up, "down": K.down, "left": K.left, "right": K.right}

# What a button may be made of: one of these, with or without Ctrl and Shift. No Windows key and no Alt, on purpose
KEY = {**KEYS, "delete": K.delete, "home": K.home, "end": K.end, "pageup": K.page_up, "pagedown": K.page_down,
       **{f"f{n}": getattr(K, f"f{n}") for n in range(1, 13)},
       **{ch: ch for ch in "abcdefghijklmnopqrstuvwxyz0123456789[];',./\\`"}}
# the + and - keys by their place on Windows, because on some keyboards the character needs Shift
KEY |= {"plus": keyboard.KeyCode.from_vk(0xBB), "minus": keyboard.KeyCode.from_vk(0xBD)} if sys.platform == "win32" \
    else {"plus": "=", "minus": "-"}
HOLD = {"ctrl": K.cmd if sys.platform == "darwin" else K.ctrl, "shift": K.shift}

MAX_BUTTONS, MAX_NAME = 12, 8  # in one set, and letters in a name

# Ready-made buttons: name, keys, picture on the iPad page, and the group it stands in there.
# The drawing ones are the shortcuts of Paint.NET, and most of them work in other drawing apps too
READY = (("Undo", "ctrl+z", "undo", 1), ("Redo", "ctrl+y", "redo", 1),
         ("Brush", "b", "brush", 2), ("Eraser", "e", "eraser", 2), ("Smaller", "[", "small", 2), ("Bigger", "]", "big", 2),
         ("Fill", "f", "", 2), ("Colors", "x", "", 2),
         ("Copy", "ctrl+c", "copy", 3), ("Paste", "ctrl+v", "paste", 3), ("Cut", "ctrl+x", "", 3), ("All", "ctrl+a", "", 3),
         ("Zoom in", "ctrl+plus", "in", 4), ("Zoom out", "ctrl+minus", "out", 4), ("Save", "ctrl+s", "", 4),
         ("Esc", "esc", "", 5), ("Enter", "enter", "", 5), ("Space", "space", "", 5), ("Shift", "shift", "", 5),
         ("Ctrl", "ctrl", "", 5), ("Tab", "tab", "", 5), ("Delete", "delete", "", 5), ("Back", "backspace", "back", 5),
         ("Left", "left", "left", 6), ("Up", "up", "up", 6), ("Down", "down", "down", 6), ("Right", "right", "rt", 6),
         *((key.upper(), key, "", 7) for key in "wasdqerf"))
SETS = {"Drawing": ("Undo", "Redo", "Brush", "Eraser", "Smaller", "Bigger", "Copy", "Paste", "Zoom in", "Zoom out"),
        "Games": ("Esc", "Enter", "Space", "Left", "Up", "Down", "Right", "W", "A", "S", "D")}


def tidy_keys(keys):
    """The keys of a button in one fixed spelling, such as ctrl+shift+z, or None if a button may not press them."""
    parts = str(keys).lower().split("+")
    held, rest = [h for h in HOLD if h in parts], [p for p in parts if p not in HOLD]
    if len(held) + len(rest) != len(parts) or len(rest) > 1 or rest and rest[0] not in KEY:
        return None
    if not rest and len(held) != 1 or "ctrl" in held and rest == ["esc"]:  # Ctrl+Esc opens the Start menu
        return None
    return "+".join(held + rest)


def tidy_buttons(chosen=None):
    """The sets of buttons as [name, keys], with everything left out that isn't allowed."""
    sets = {name: [[n, k] for wanted in names for n, k, *_ in READY if n == wanted] for name, names in SETS.items()}
    for name in sets:
        given = chosen.get(name) if isinstance(chosen, dict) else None
        if isinstance(given, list):
            sets[name], used = [], set()
            for one in given:
                if not (isinstance(one, (list, tuple)) and len(one) == 2 and all(isinstance(i, str) for i in one)):
                    continue
                label, keys = "".join(ch for ch in one[0] if ch.isprintable()).strip()[:MAX_NAME], tidy_keys(one[1])
                if label and keys and keys not in used and len(used) < MAX_BUTTONS:
                    used.add(keys)
                    sets[name].append([label, keys])
    return sets


def button_faces(sets):
    """The same buttons as the iPad page draws them. One key on its own can be held down there."""
    known = {(name, keys): (icon, group) for name, keys, icon, group in READY}
    faces = {}
    for name, buttons in sets.items():
        faces[name] = []
        for label, keys in buttons:
            icon, group = known.get((label, keys), ("", 0))
            faces[name].append({"name": label, "k": keys, "icon": icon, "group": group, "hold": "+" not in keys})
    return faces


class Screen:
    """Takes pictures of one monitor. mss must stay on one thread, so it gets its own.
    Another one packs them, so the next picture can be taken in the meantime."""
    FULL = (0.0, 0.0, 1.0, 1.0)

    def __init__(self, index, width, quality):
        self.index, self.width, self.quality = index, width, quality
        self.pool, self.packer = ThreadPoolExecutor(1), ThreadPoolExecutor(1)
        self.grabber = None
        self.last = None
        self.packed = (0, 0, 0)  # width, height and quality of the newest picture
        self.part = self.FULL  # left, top, width and height of what the iPad is zoomed in on

    def _open(self):
        self.grabber = self.grabber or getattr(mss, "MSS", mss.mss)()
        monitors = self.grabber.monitors[1:]
        self.count = len(monitors)
        if not 1 <= self.index <= len(monitors):
            raise SystemExit(f"There is no screen {self.index}. This laptop has {len(monitors)}.")
        return monitors[self.index - 1]

    def _next(self):
        """Move to the next monitor and tell where it is."""
        self._open()
        self.index, self.last, self.part = self.index % self.count + 1, None, self.FULL
        return self._open()

    def _shot(self, force, due):
        # wait here and not in asyncio, whose naps on Windows can last 16 ms too long
        time.sleep(max(0, due - time.perf_counter()))
        area = self._open()
        x, y, w, h = self._pixels(area["width"], area["height"])
        raw = self.grabber.grab({"left": area["left"] + x, "top": area["top"] + y, "width": w, "height": h})
        if not force and (x, y, raw.raw) == self.last:
            return None  # nothing moved, so send nothing
        self.last = (x, y, raw.raw)
        return raw, (x / area["width"], y / area["height"], w / area["width"], h / area["height"])

    def _pixels(self, width, height):
        """The part the iPad is zoomed in on, in whole pixels. Taking only that part keeps small details sharp."""
        x, y, w, h = self.part
        left, top = min(int(x * width), width - 16), min(int(y * height), height - 16)
        right, bottom = min(width, math.ceil((x + w) * width)), min(height, math.ceil((y + h) * height))
        return left, top, max(16, right - left), max(16, bottom - top)

    def zoom(self, x, y, w, h):
        part = tuple(min(1.0, max(0.0, float(n))) for n in (x, y, w, h))
        if all(map(math.isfinite, part)):
            self.part = part

    def _pack(self, shot):
        raw, part = shot
        image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        if image.width > self.width:
            image = image.resize((self.width, round(image.height * self.width / image.width)), Image.BILINEAR)
        out = io.BytesIO()
        out.write(struct.pack(">4H", *(round(n * 65535) for n in part)))  # tells the iPad which part this is
        near = part[2] * part[3] < 0.5  # few pixels, each shown large, so spend more on them
        quality = max(self.quality, 85) if near else self.quality
        image.save(out, "JPEG", quality=quality, **({"subsampling": 0} if near else {}))
        self.packed = (*image.size, quality)
        return out.getvalue()

    def run(self, fn, *args):
        return asyncio.get_running_loop().run_in_executor(self.pool, fn, *args)

    async def area(self):
        return await self.run(self._open)

    async def next(self):
        return await self.run(self._next)

    async def shot(self, force=False, due=0.0):
        return await self.run(self._shot, force, due)

    async def pack(self, shot):
        return await asyncio.get_running_loop().run_in_executor(self.packer, self._pack, shot)


def windows_mover():
    """Move the mouse as real input. Setting the cursor position, which pynput does, lets Windows
    skip the points in between, and a drawing app may then join up only the start and end."""
    from ctypes import wintypes

    class MouseInput(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD),
                    ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

    class Input(ctypes.Structure):  # the mouse is the largest kind of input, so no union is needed
        _fields_ = [("type", wintypes.DWORD), ("mi", MouseInput)]

    user = ctypes.WinDLL("user32")
    user.SendInput.argtypes, user.SendInput.restype = (wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int), wintypes.UINT
    # MOVE | MOVE_NOCOALESCE (keep every point) | VIRTUALDESK (all monitors) | ABSOLUTE
    flags = 0x0001 | 0x2000 | 0x4000 | 0x8000

    last = 0.0

    def move(x, y):
        nonlocal last
        # when Wi-Fi delivers many points at once, leave a moment for the drawing app to see each one
        time.sleep(max(0, last + 0.003 - time.perf_counter()))
        last = time.perf_counter()
        left, top, width, height = (user.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        # Windows wants 0 to 65535 across all monitors; rounding up lands on the exact pixel
        dx, dy = -(-(x - left) * 65536 // width), -(-(y - top) * 65536 // height)
        event = Input(0, MouseInput(dx, dy, 0, flags, 0, 0))
        return user.SendInput(1, ctypes.byref(event), ctypes.sizeof(Input)) == 1

    return move


class Steady:
    """Turns the points of one Pencil stroke into a smooth line. Safari sends only about 60 points a second
    over plain http, and each one shakes a little, so the raw line has corners and an uneven width."""
    # how firmly slow movement is held steady, and how quickly that lets go as the Pencil speeds up
    LEVELS = {1: (2.2, 0.018), 2: (1.2, 0.009)}
    STEP, NEAR = 8, 4        # pixels between filled-in points, and the least worth sending
    PAUSE = 0.0035           # seconds one point takes to send, so filling in never falls behind
    LANDING = 0.12           # seconds in which the pressure may only drop, because a landing Pencil hits harder than it draws

    def __init__(self, level, x, y, pressure, tilt_x, tilt_y, stamp, zoom=1.0):
        """While zoomed in, the same hand movement covers fewer pixels of the laptop, so distances count for more."""
        self.floor, self.gain = self.LEVELS[level]
        self.gain, self.dot = self.gain * zoom, 6 / zoom
        self.step, self.near = max(2, self.STEP / zoom), max(1, self.NEAR / zoom)
        self.time, self.speed = stamp / 1000, 0.0
        self.born, self.low, self.top = self.time, pressure, pressure
        self.goal = self.now = self.before = self.mid = self.sent = (x, y, pressure, tilt_x, tilt_y)
        self.home, self.far = (x, y), 0.0  # where it began, and how far from there it has been

    @staticmethod
    def _part(cutoff, dt):
        """How much of the way to go in this time, for a filter that lets through changes slower than cutoff (Hz)."""
        return 1 - math.exp(-2 * math.pi * cutoff * dt)

    @staticmethod
    def _mix(a, b, part):
        return tuple(i + (j - i) * part for i, j in zip(a, b))

    def add(self, x, y, pressure, tilt_x, tilt_y, stamp):
        """The next point from the iPad. Gives the points to draw now."""
        dt = min(0.05, max(0.004, stamp / 1000 - self.time))
        self.time = max(self.time, stamp / 1000)
        self.top = max(self.top, pressure)
        if self.time - self.born < self.LANDING:
            pressure = self.low = min(self.low, pressure)
        new = (x, y, pressure, tilt_x, tilt_y)
        self.far = max(self.far, math.dist(new[:2], self.home))
        self.speed += (math.dist(new[:2], self.goal[:2]) / dt - self.speed) * self._part(4, dt)
        self.goal = new
        place = self._part(self.floor + self.gain * self.speed, dt)
        self.before, self.now = self.now, (self._mix(self.now[:2], new[:2], place)
                                           + self._mix(self.now[2:], new[2:], self._part(3, dt)))
        # a curve between the middles of each two points, bending towards the point they share, has no corners
        start, self.mid = self.mid, self._mix(self.before, self.now, 0.5)
        return self._curve(start, self.before, self.mid, max(1, int(dt / self.PAUSE)))

    def wait(self, seconds):
        """The Pencil is resting, so let the line catch up with it."""
        return self.add(*self.goal, (self.time + seconds) * 1000)

    def end(self):
        """The rest of the line, up to exactly where the Pencil was lifted."""
        if self.far < self.dot and self.time - self.born < 0.3:  # a dot, which is as big as the tap was firm
            return [self.goal[:2] + (self.top,) + self.now[3:]]
        goal = self.goal[:2] + self.now[2:]
        points = self._curve(self.mid, self.now, goal, 12)
        if self.sent[:2] != goal[:2]:
            points.append(goal)
        return points

    def _curve(self, start, bend, stop, most):
        length = math.dist(start[:2], bend[:2]) + math.dist(bend[:2], stop[:2])
        count = min(most, max(1, math.ceil(length / self.step)))
        points = []
        for i in range(1, count + 1):
            t = i / count
            point = self._mix(self._mix(start, bend, t), self._mix(bend, stop, t), t)
            # points closer than this only show the rounding to whole pixels
            if math.dist(point[:2], self.sent[:2]) >= self.near or abs(point[2] - self.sent[2]) > 0.03:
                points.append(point)
                self.sent = point
        return points


class WindowsPen:
    """A pen that Windows sees as a real one, so drawing apps get pressure and tilt. Needs Windows 10 1809 or newer."""
    HOVER, TOUCH, DOWN, UPDATE, UP = 0x2, 0x4, 0x10000, 0x20000, 0x40000
    REPEAT = 0.05  # Windows lifts a pen it hears nothing from for about a second

    def __init__(self):
        from ctypes import wintypes as w

        class PointerInfo(ctypes.Structure):
            _fields_ = [("type", w.DWORD), ("id", w.DWORD), ("frame", w.DWORD), ("flags", w.DWORD),
                        ("source", w.HANDLE), ("window", w.HWND), ("pixel", w.POINT), ("himetric", w.POINT),
                        ("pixel_raw", w.POINT), ("himetric_raw", w.POINT), ("time", w.DWORD), ("history", w.DWORD),
                        ("data", ctypes.c_int32), ("keys", w.DWORD), ("counter", ctypes.c_uint64), ("button", ctypes.c_int)]

        class PenInfo(ctypes.Structure):
            _fields_ = [("pointer", PointerInfo), ("flags", w.DWORD), ("mask", w.DWORD), ("pressure", w.DWORD),
                        ("rotation", w.DWORD), ("tilt_x", ctypes.c_int32), ("tilt_y", ctypes.c_int32)]

        class Either(ctypes.Union):  # Windows expects room for its touch input, which is 48 bytes more than PointerInfo
            _fields_ = [("pen", PenInfo), ("size", ctypes.c_byte * (ctypes.sizeof(PointerInfo) + 48))]

        class TypeInfo(ctypes.Structure):
            _fields_ = [("type", w.DWORD), ("u", Either)]

        self.user = ctypes.WinDLL("user32")  # an older Windows raises AttributeError in the next lines
        create, self.inject = self.user.CreateSyntheticPointerDevice, self.user.InjectSyntheticPointerInput
        create.argtypes, create.restype = (w.DWORD, w.ULONG, w.DWORD), w.HANDLE
        self.inject.argtypes, self.inject.restype = (w.HANDLE, ctypes.POINTER(TypeInfo), w.UINT), w.BOOL
        self.user.DestroySyntheticPointerDevice.argtypes = (w.HANDLE,)
        self.user.DestroySyntheticPointerDevice.restype = None
        self.device = create(3, 1, 3)  # a pen, one of it, without Windows drawing its own ripples
        if not self.device:
            raise OSError("Windows did not make a pen")
        self.info = TypeInfo(3)
        self.info.u.pen.pointer.type = 3
        self.touching, self.last, self.line, self.landing = False, 0.0, None, None

    def _send(self, flags):
        # the same short pause as the mouse, so the drawing app sees every point
        if sys.version_info >= (3, 11):
            time.sleep(max(0, self.last + 0.003 - time.perf_counter()))
        while time.perf_counter() < self.last + 0.003:
            pass  # older Pythons can only sleep in steps of up to 16 ms on Windows, which is too long here
        self.last = time.perf_counter()
        self.info.u.pen.pointer.flags = flags
        return bool(self.inject(self.device, ctypes.byref(self.info), 1))

    def _aim(self, x, y, pressure, tilt_x, tilt_y):
        pen, point = self.info.u.pen, self.info.u.pen.pointer.pixel
        # counted from the corner of all monitors together
        point.x, point.y = round(x) - self.user.GetSystemMetrics(76), round(y) - self.user.GetSystemMetrics(77)
        pen.mask = 0x1 | 0x4 | 0x8  # pressure and both tilts are filled in
        pen.pressure = max(1, round(min(1, max(0, pressure)) ** PRESSURE_CURVE * 1024))
        pen.tilt_x, pen.tilt_y = (max(-90, min(90, round(t))) for t in (tilt_x, tilt_y))

    def down(self, level, zoom, x, y, *feel):
        """Touch down. The level says how steady the line should be, and feel ends with the time in ms."""
        self.level, self.zoom, self.landing = level, zoom, [(x, y, *feel)]
        self._aim(x, y, *feel[:3])
        self.info.u.pen.pressure = 0
        return self._send(self.HOVER | self.UPDATE)  # arrive above the spot first, as a real pen does

    def _land(self):
        """Touch the screen once the first few points are in, a little softer than the softest of them. The iPad's first
        pressure is often too high, which would start the line with a blob."""
        points, self.landing = self.landing, None
        x, y, _, tilt_x, tilt_y, stamp = points[0]
        soft = 0.6 * min(p[2] for p in points)  # the line then grows to its real width
        self.line = Steady(self.level, x, y, soft, tilt_x, tilt_y, stamp, self.zoom)
        self.line.top = self.line.low = points[0][2]
        self._aim(x, y, soft, tilt_x, tilt_y)
        self.touching = self._send(self.HOVER | self.TOUCH | self.DOWN)
        for point in points[1:]:
            self._draw(self.line.add(*point))

    def _draw(self, points):
        for point in points if self.touching else ():
            self._aim(*point)
            self._send(self.HOVER | self.TOUCH | self.UPDATE)

    def move(self, x, y, *feel):
        if self.landing is None:
            self._draw(self.line.add(x, y, *feel))
        else:
            pressure, tilt_x, tilt_y, stamp = feel
            self.landing.append((x, y, pressure, tilt_x, tilt_y, stamp))
            if len(self.landing) == 3:
                self._land()

    def up(self):
        if self.landing:
            self._land()
        if self.touching:
            self._draw(self.line.end())
            self.touching, self.info.u.pen.pressure = False, 0
            self._send(self.UP)

    def refresh(self):
        """Say again where the pen is, for when it is held still."""
        if self.landing and time.perf_counter() - self.last >= self.REPEAT:
            self._land()
        if self.touching and time.perf_counter() - self.last >= self.REPEAT:
            self._draw(self.line.wait(self.REPEAT))
        if self.touching and time.perf_counter() - self.last >= self.REPEAT:
            self._send(self.HOVER | self.TOUCH | self.UPDATE)

    def close(self):
        self.up()
        self.user.DestroySyntheticPointerDevice(self.device)


def windows_typer():
    """Type a character exactly as the iPad sent it, whatever the laptop's keyboard layout or Caps Lock."""
    from ctypes import wintypes

    class KeyInput(ctypes.Structure):
        _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

    class Either(ctypes.Union):  # Windows checks the size, which is that of its mouse input
        _fields_ = [("ki", KeyInput), ("size", ctypes.c_byte * (32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 24))]

    class Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", Either)]

    user = ctypes.WinDLL("user32")
    user.SendInput.argtypes, user.SendInput.restype = (wintypes.UINT, ctypes.c_void_p, ctypes.c_int), wintypes.UINT

    def type_char(ch):
        raw = ch.encode("utf-16-le")  # an emoji is two units, sent together
        units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
        # 1 = keyboard; 0x4 = UNICODE, 0x2 = KEYUP
        events = [Input(1, Either(ki=KeyInput(0, u, 0x4 | up, 0, 0))) for up in (0, 0x2) for u in units]
        user.SendInput(len(events), (Input * len(events))(*events), ctypes.sizeof(Input))

    return type_char


class Hands:
    """Turns messages from the iPad into mouse and key presses. It all happens on one thread, in order,
    because the short pauses between points would otherwise hold up the pictures."""

    def __init__(self, area, app):
        self.area, self.mouse, self.keys, self.held = area, mouse.Controller(), keyboard.Controller(), None
        self.thread = ThreadPoolExecutor(1)
        self.down = {}  # buttons held on the iPad, and since when
        self.app, self.pen = app, None  # the pen is made the first time it is needed
        self.real_move = windows_mover() if sys.platform == "win32" else None
        self.type_char = windows_typer() if sys.platform == "win32" else self.keys.type

    def do(self, fn, *args):
        return asyncio.get_running_loop().run_in_executor(self.thread, fn, *args)

    def spot(self, x, y):
        a = self.area
        x, y = min(1, max(0, float(x))), min(1, max(0, float(y)))
        return a["left"] + x * (a["width"] - 1), a["top"] + y * (a["height"] - 1)

    def move(self, x, y, *feel):
        """feel is the pressure, both tilts and the time, which only the Pencil sends."""
        x, y = self.spot(x, y)
        if self.held == "pen":
            return self.pen.move(x, y, *map(float, feel))
        x, y = round(x), round(y)
        if not (self.real_move and self.real_move(x, y)):
            self.mouse.position = (x, y)

    def pen_down(self, x, y, feel, zoom):
        """Start a stroke with pressure. If Windows can't, the answer is False and the mouse does it instead."""
        if self.pen is None:
            try:
                self.pen = WindowsPen()
            except (AttributeError, OSError):
                self.pen = False
        return bool(self.pen) and self.pen.down(self.app.pressure, zoom, *self.spot(x, y), *feel)

    def release(self):
        held, self.held = self.held, None
        if held == "pen":
            self.pen.up()
        elif held:
            self.mouse.release(held)

    def close(self):
        """Never leave the mouse, a key or the pen stuck down."""
        self.release()
        for keys in list(self.down):
            self.let_go(keys)
        if self.pen:
            self.pen.close()

    async def keep(self):
        """Keeps a pen that is held still from being lifted."""
        while True:
            await asyncio.sleep(WindowsPen.REPEAT)
            await self.do(self.still)

    def still(self):
        if self.held == "pen":
            self.pen.refresh()

    def write(self, text, delete):
        """Delete some letters, then type. Autocorrect on the iPad replaces a word this way."""
        for _ in range(max(0, min(MAX_TEXT, int(delete)))):
            self.keys.tap(K.backspace)
        for ch in str(text)[:MAX_TEXT]:
            if ch in "\n\t":
                self.keys.tap(K.enter if ch == "\n" else K.tab)
            elif unicodedata.category(ch) not in ("Cc", "Cs"):  # no control characters
                self.type_char(ch)

    def tap(self, *combo):
        for k in combo:
            self.keys.press(k)
        time.sleep(0.03)  # games miss presses that are too short
        for k in reversed(combo):
            self.keys.release(k)

    def press(self, keys):
        """A button on the iPad. Only the ones chosen on the laptop work, whatever the iPad asks for."""
        if keys in self.down or not any(keys == k for buttons in self.app.buttons.values() for _, k in buttons):
            return
        if keys == "esc" and "ctrl" in self.down or keys == "ctrl" and "esc" in self.down:
            return  # together they open the Start menu
        parts = keys.split("+")
        if len(parts) > 1:
            return self.tap(*(HOLD.get(p) or KEY[p] for p in parts))
        self.down[keys] = time.perf_counter()
        self.keys.press(HOLD.get(keys) or KEY[keys])

    def let_go(self, keys):
        since = self.down.pop(keys, None)
        if since is not None:
            time.sleep(max(0, since + 0.03 - time.perf_counter()))
            self.keys.release(HOLD.get(keys) or KEY[keys])

    def safely(self, m):
        try:
            self.handle(m)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            pass  # not a message the page sends

    def handle(self, m):
        kind = m.get("t")
        if kind == "down":
            self.release()
            feel = [float(n) for n in m.get("feel", ())]
            # the right button stays with the mouse, which every app understands
            if self.app.pressure and sys.platform == "win32" and len(feel) == 4 and not m.get("right") \
                    and self.pen_down(m["x"], m["y"], feel, min(8.0, max(1.0, float(m.get("zoom", 1))))):
                self.held = "pen"
                return
        if kind in ("move", "down") or kind == "up" and self.held != "pen":  # a pen lifts from where it was
            self.move(m["x"], m["y"])
        elif kind == "path":  # every point the Pencil passed through since the last message
            for x, y, *feel in m["p"]:
                self.move(x, y, *feel)
        if kind == "down":
            self.held = mouse.Button.right if m.get("right") else mouse.Button.left
            self.mouse.press(self.held)
        elif kind in ("up", "cancel"):
            self.release()
        elif kind == "scroll":
            self.mouse.scroll(0, max(-5, min(5, int(m["dy"]))))
        elif kind == "text":
            self.write(m.get("s", ""), m.get("del", 0))
        elif kind == "key" and m.get("k") in KEYS:
            if not (m["k"] == "esc" and "ctrl" in self.down):
                self.tap(KEYS[m["k"]])
        elif kind == "press":
            self.press(str(m["k"]))
        elif kind == "let go":
            self.let_go(str(m["k"]))


class Terminal:
    """Shows what is happening and asks the person at the laptop, in a plain text window.
    No answer, or no keyboard to answer with, means no. The Windows app has its own, in window.py."""

    def __init__(self):
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in sys.stdin or ():
            self.lines.put(line.strip().lower())

    def waiting(self, app):
        if app.certificate:  # the address alone is not enough, because the iPad has to know the certificate
            print(f"\n  Scan this with the camera of your iPad or phone. To connect again on a page that is still open, type {app.code}.\n")
        else:
            print(f"\n  On your device, open:  {app.url}\n  Code:                  {app.code}\n")
        try:
            import qrcode
            q = qrcode.QRCode(border=2)
            q.add_data(app.link)
            q.print_ascii(invert=True)
            if not app.certificate:
                print("  Or scan this with its camera.")
        except Exception:
            print(f"  {app.link}" if app.certificate else "")
        print(f"  Encrypted with {app.safe}." if app.safe else
              "  NOT ENCRYPTED: use your home Wi-Fi only. See Safety in README.md.")
        print("  Press Ctrl+C here to stop.\n", flush=True)

    def connected(self, who, silent=False):
        print("Connected.", flush=True)

    def note(self, text):
        print(f"\n  {text}", flush=True)

    def sound(self, state):
        print({"on": "Your device plays the laptop's sound.", "off": "The sound is off.",
               "none": "Your device wants the sound, but this laptop has no speakers or headphones."}[state], flush=True)

    def locked(self):
        print("\n  Too many wrong codes. Someone may be guessing, so this program has closed.", flush=True)
        os._exit(1)

    async def allow(self, who, back=False, may=False, seconds=ASK_SECONDS):
        while not self.lines.empty():
            self.lines.get()  # an old key press must not count as a yes
        print(f"\a\n  {who} {'was connected before' if back else 'has the right code'}. Let it see and control this laptop?")
        print("  Type y and press Enter to allow, or just Enter to refuse: ", end="", flush=True)
        stop = time.monotonic() + seconds
        while time.monotonic() < stop:
            if not self.lines.empty():
                return self.lines.get() in ("y", "yes")
            await asyncio.sleep(0.1)
        print("\n  No answer, so it was refused.", flush=True)
        return False


class App:
    def __init__(self, screen, url, fps, private, laptop, pressure=0, certificate=None, memory=None):
        self.certificate, self.renewed = certificate, lambda certificate: None  # only with LaPad's own encryption
        self.pressure = pressure  # 0: the Pencil is a mouse, as games expect. 1: a pen. 2: an extra steady pen
        self.screen, self.url, self.fps, self.private, self.laptop = screen, url, fps, private, laptop
        self.buttons, self.look = tidy_buttons(), {}  # look: the theme and the hand, as the iPad page wants them
        self.busy, self.waiting, self.rounds, self.locked, self.live = False, 0, 0, False, None
        self.key, self.key_ends = "", 0.0  # lets the iPad that is or was connected come back
        self.sound, self.ear = True, None  # may the device hear the laptop, and what listens while it does
        self.alone = False  # is the laptop muted while the device plays its sound
        self.memory, self.device = memory, None  # the devices that may come back any day, and which of them has the key
        self.returning, self.closing = False, set()
        self.stream = None  # livestream mode, which only the Windows app has
        self.activity = None  # what the Activity page shows, also only there
        self.new_code()

    @property
    def link(self):
        """What the QR code holds. Browsers keep the part after # to themselves, so GitHub never gets it."""
        if self.certificate:
            return f"{secure.PAGE}#{self.url.removeprefix('https://')}/{self.certificate.fingerprint}/{self.code}"
        return f"{self.url}/#{self.code}"

    @property
    def safe(self):
        """What encrypts the connection, or nothing if it isn't encrypted."""
        return "LaPad" if self.certificate else "Tailscale" if self.private else ""

    @property
    def full(self):
        return self.waiting >= MAX_WAITING

    def new_code(self):
        self.code, self.wrong = f"{secrets.randbelow(10**6):06d}", 0
        self.freshen()

    def freshen(self):
        """Move on to a new certificate when it is time. Tells if it did."""
        if not self.certificate:
            return False
        planned = self.memory.certificate() if self.memory else None
        if planned is self.certificate or not planned and not self.certificate.old:
            return False
        self.certificate = planned or secure.Certificate()
        self.renewed(self.certificate)
        return True

    @property
    def place(self):
        """What a remembered device is tied to, besides its secret. None: without encryption nothing is remembered,
        because somebody on the Wi-Fi could read the secret and use it."""
        return "" if self.certificate else self.url if self.private else None

    def announce(self):
        self.laptop.waiting(self)

    def unlock(self):
        """Only the person at the laptop can do this."""
        self.locked, self.rounds = False, 0
        self.new_code()
        self.announce()

    async def disconnect(self, closing=False):
        """The person at the laptop wants the iPad gone, so it may not come back by itself. A remembered device
        doesn't need a code, but this makes the laptop ask before it lets it in again. Closing LaPad doesn't."""
        self.key = ""
        if self.live and self.device:
            if not closing:
                self.memory.ask_next(self.device)
            await self.refuse(self.live, "LaPad stopped on the laptop. Once it is open there again, tap Reconnect." if closing else
                              "Disconnected on the laptop. If you reconnect, it asks there first.", keep=True, wait=not closing)
        elif self.live:
            await self.refuse(self.live, "Disconnected on the laptop. Use the code it shows now to connect again.")

    async def forget(self, name=None):
        """The person at the laptop wants one device, or all of them, to need a code again. One that is here has to go."""
        here = self.device and name in (None, self.device["id"])
        try:
            self.memory.forget(name)
        finally:
            if here:
                self.key, self.device = "", None
                if self.live:
                    await self.refuse(self.live, "The laptop forgot this device. Use the code it shows now to connect again.", forget=True)

    def knows(self, key):
        """Is this the iPad that is connected, or was until a moment ago? Its key is too long to guess."""
        return bool(self.key) and hmac.compare_digest(key.encode(), self.key.encode()) \
            and (self.live is not None or time.monotonic() < self.key_ends)

    async def make_room(self):
        """The same iPad is back before the laptop noticed that its old connection is dead, so end that one."""
        old = self.live
        if old:
            self.returning = True
            task = asyncio.ensure_future(self.refuse(old, "LaPad is open in another tab.", keep=True))
            self.closing.add(task)  # not waited for, because a dead connection takes long to close
            task.add_done_callback(self.closing.discard)
            for _ in range(60):
                if self.live is not old:
                    break
                await asyncio.sleep(0.05)
            self.returning = False

    async def dress(self, sets, look):
        """Change the buttons and the look, also on an iPad that is connected right now."""
        self.buttons, self.look = sets, look
        if self.live and not self.live.closed:
            try:
                await self.live.send_json({"t": "buttons", "buttons": button_faces(sets), "look": look})
            except ConnectionError:
                pass  # the iPad left

    @property
    def audible(self):
        return self.sound and sound.works

    async def hear(self, allowed):
        """The person at the laptop decides if the device may play the laptop's sound."""
        self.sound = allowed
        if not allowed:
            self.listen(None, False)
        if self.live and not self.live.closed:
            try:
                await self.live.send_json({"t": "sound", "can": self.audible})
            except ConnectionError:
                pass  # the iPad left

    def only(self, on):
        """Play the sound only on the device, with the laptop muted, or on both."""
        self.alone = on
        if self.ear:
            self.ear.alone = on

    def listen(self, ws, on):
        """Start or stop sending the sound. The device asks for it, and it is off until then."""
        if self.ear:
            self.ear.stop()
            self.ear = None
            self.laptop.sound("off")
        if on and self.audible:
            async def tell(state):
                try:
                    await ws.send_json({"t": "sound", "can": True, "none": state == "none"})
                except ConnectionError:
                    pass  # the iPad left

            def heard(state):
                self.laptop.sound(state)
                if state in ("on", "none"):
                    self.telling = asyncio.ensure_future(tell(state))

            self.ear = sound.Ear(getattr(ws, "send_sound", ws.send_bytes), heard, alone=self.alone)

    async def ask(self, ws, who, back, may):
        """Wait for an answer on the laptop, or for the iPad to give up and leave."""
        answer = asyncio.ensure_future(self.laptop.allow(who, back, may))
        left = asyncio.ensure_future(ws.receive())
        try:
            await asyncio.wait((answer, left), return_when=asyncio.FIRST_COMPLETED)
            return not left.done() and answer.result()
        finally:
            for task in (answer, left):
                task.cancel()
            await asyncio.gather(answer, left, return_exceptions=True)

    def guess(self, given):
        """Right or wrong is counted at once, so many guesses at the same moment gain nothing."""
        if hmac.compare_digest(given.encode(), self.code.encode()):
            return True
        self.wrong += 1
        if self.wrong >= MAX_WRONG:
            self.rounds += 1
            if self.rounds >= MAX_ROUNDS:
                self.locked = True
                self.new_code()
                self.laptop.locked()
                return False
            self.laptop.note("Too many wrong codes, so here is a new one.")
            self.new_code()
            self.announce()
        return False

    async def refuse(self, ws, why, keep=False, wait=False, forget=False):
        """keep tells the page that it may try again with the key it has, wait that it may do so only when it is
        tapped, and forget that this laptop doesn't remember it."""
        try:
            await ws.send_json({"t": "no", "why": why, "keep": keep, "wait": wait, "forget": forget})
        except ConnectionError:
            pass  # the iPad already left
        await ws.close()
        return ws

    async def page(self, _):
        return web.FileResponse(PAGE, headers={
            "Cache-Control": "no-store", "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "img-src 'self'; "
            f"connect-src {self.url.replace('http', 'ws', 1)}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})

    async def icon(self, _):
        return web.FileResponse(ICON, headers={"X-Content-Type-Options": "nosniff"})

    async def socket(self, request):
        # Only the page this program serves may connect, not some other website open on the same device
        if request.headers.get("Origin") != self.url or "http://" + request.host != self.url:
            raise web.HTTPForbidden()
        if self.locked or self.full:
            raise web.HTTPServiceUnavailable()
        self.waiting += 1
        ws = web.WebSocketResponse(heartbeat=5, max_msg_size=4096, compress=False)
        try:
            await ws.prepare(request)
        except BaseException:
            self.waiting -= 1
            raise
        return await self.talk(ws, request.remote)

    async def talk(self, ws, who):
        """Everything from the code to the goodbye. The caller has already added this iPad to self.waiting."""
        try:
            try:
                hello = await ws.receive_json(timeout=10)
                given, key = str(hello.get("code", ""))[:20], str(hello.get("key", ""))[:100]
                mine, kind = str(hello.get("mine", ""))[:100], str(hello.get("kind", ""))[:20]
            except Exception:
                await ws.close()
                return ws
            place, device = self.place, None
            if self.private:  # Tailscale makes sure that an address can't be borrowed
                place = who if is_tailscale(who) else None
            if self.memory and not self.locked and place is not None:
                device = self.memory.find(mine, place)
            back = not self.locked and self.knows(key)
            same = back or bool(device) and device is self.device
            if same:
                await self.make_room()
            if self.busy:
                return await self.refuse(ws, "The laptop is busy with another connection. Look at the laptop.", keep=back or bool(device))
            if mine and not device and not given:  # the secret is too long to guess, so this doesn't count as one either
                await asyncio.sleep(1)
                return await self.refuse(ws, "This laptop doesn't remember this device. Use the code it shows now.", forget=True)
            if key and not back and not device:  # not a guess at the code, so it doesn't count as one
                await asyncio.sleep(1)
                return await self.refuse(ws, "It has been a while, or LaPad was closed. Use the code the laptop shows now.")
            if not back and not device and (self.locked or not self.guess(given)):
                await asyncio.sleep(1)
                return await self.refuse(ws, "That code didn't match. Check the laptop.")
            self.busy = True
            # a remembered device that comes in by itself is made visible, unless it was here a moment ago
            silent = bool(device) and not (device is self.device and time.monotonic() < self.key_ends)
            if device and device is not self.device:
                self.key = ""        # whoever was here before needs a new one
            elif not back and not device:
                self.new_code()      # each code works once
                self.key = ""
                self.device = None
            try:
                # Without encryption somebody on the Wi-Fi could have seen the key, so the laptop still has to say yes
                easy = back and bool(self.safe) or device and not device["ask"]
                may = bool(self.memory) and place is not None and not back and not device
                allowed = easy or await self.ask(ws, who, back or bool(device), may)
            except BaseException:
                self.busy = False
                raise
            if device and device not in self.memory.devices:
                allowed = False  # forgotten while the laptop was asking
            if not allowed or ws.closed:
                self.busy, self.key = False, "" if not allowed and not ws.closed else self.key
                self.announce()
                self.laptop.note("The device was not connected.")
                return await self.refuse(ws, "The laptop didn't allow it. Use the new code to try again." if not device else
                                         "The laptop didn't allow it.", keep=bool(device), wait=bool(device))
        finally:
            self.waiting -= 1
        self.rounds, self.live = 0, ws
        self.key = self.key or secrets.token_urlsafe(32)
        known = self.remember(may and allowed == "remember", device, kind, place)
        self.laptop.connected(who, silent and bool(easy))
        if self.activity:
            self.activity.came(kind, who, self.safe, same)
        hands = sender = keeper = None
        why = "Your device left. It connects again by itself when you go back to it." if self.safe else \
            "Your device left. When you go back to it, just click Allow here."
        try:
            self.screen.part = self.screen.FULL
            hands = Hands(await self.screen.area(), self)
            if self.stream:
                self.stream.came()
            room = asyncio.Semaphore(IN_FLIGHT)
            await ws.send_json({"t": "ok", "screens": self.screen.count, "private": bool(self.safe),
                                "buttons": button_faces(self.buttons), "look": self.look, "key": self.key, "mine": known,
                                "sound": self.audible, "stream": self.stream.for_page() if self.stream else None})
            sender = asyncio.create_task(self.send(ws, room))
            keeper = asyncio.create_task(hands.keep())
            touched, jobs = time.monotonic(), deque()
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    m = json.loads(msg.data)
                    if m.get("t") == "drawn":
                        if self.activity:
                            self.activity.shown()
                        if room._value < IN_FLIGHT:
                            room.release()
                    elif m.get("t") == "sound":
                        self.listen(ws, m.get("on") is True)
                    elif m.get("t") == "ping":  # the page measures the delay with it
                        await ws.send_json({"t": "pong"})
                    else:
                        touched = time.monotonic()
                        if self.stream:
                            self.stream.heard(m)
                        if m.get("t") in ("typing", "cover"):
                            self.screen.last = None  # the page may have skipped pictures, so send it one again
                        elif m.get("t") == "screen":
                            await hands.do(hands.release)
                            hands.area = await self.screen.next()
                        elif m.get("t") == "zoom":
                            self.screen.zoom(*m["part"])
                        else:  # carry on at once, but never fall more than 100 messages behind
                            jobs.append(hands.do(hands.safely, m))
                            if len(jobs) > 100:
                                await jobs.popleft()
                except (ValueError, KeyError, TypeError, AttributeError, ConnectionError):
                    pass
                if time.monotonic() - touched > IDLE:
                    why, self.key = "Disconnected, because nobody touched the screen for a while.", ""
                    await self.refuse(ws, "Disconnected, because nobody touched the screen for a while.", keep=bool(self.device), wait=True)
                    break
        finally:
            self.listen(None, False)
            for task in (sender, keeper):
                if task:
                    task.cancel()
            if hands:
                await hands.do(hands.close)
                hands.thread.shutdown(wait=False)
            if self.activity:
                self.activity.left(bool(self.key))
            self.busy, self.live, self.key_ends = False, None, time.monotonic() + AWAY
            if not self.returning:
                self.announce()
                self.laptop.note(why if self.key else "Your device disconnected.")
        return ws

    def remember(self, new, device, kind, place):
        """What a remembered device has to know for next time, or None for one that isn't remembered."""
        secret = None
        if new:
            try:
                device, secret = self.memory.add(kind, place, self.certificate)
            except OSError:
                self.laptop.note("This device can't be remembered, because LaPad couldn't save it.")
        if not device:
            return None
        if not new:
            self.memory.welcome(device, self.certificate)
        self.device = device
        known = {"at": self.url.split("//")[1], "name": f"{socket.gethostname()}.local",  # in case the address changes
                 "prints": [c.fingerprint for c in self.memory.certificates] if self.certificate else []}
        return known | ({"pass": secret} if secret else {})

    async def send(self, ws, room):
        first, due, packing = True, 0.0, set()

        async def ship(raw):
            try:
                picture = await self.screen.pack(raw)
                if self.activity:
                    self.activity.sent(len(picture))
                await ws.send_bytes(picture)
            except ConnectionError:
                pass  # the iPad left
            except Exception as e:
                await trouble(e)

        async def trouble(e):
            self.laptop.note(f"The screen could not be captured: {e}")
            await ws.close()

        try:
            while not ws.closed:
                await room.acquire()
                raw = await self.screen.shot(first, due)
                due = max(due + 1 / self.fps, time.perf_counter())
                if raw:
                    first = False
                    task = asyncio.create_task(ship(raw))
                    packing.add(task)
                    task.add_done_callback(packing.discard)
                else:
                    room.release()
        except (ConnectionError, asyncio.CancelledError):
            pass
        except Exception as e:
            await trouble(e)


def lan_ip():
    """The laptop's address on the Wi-Fi. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def tailscale_ip():
    """This laptop's address on your private Tailscale network, if you use it."""
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.split()
        return next((i for i in out if is_tailscale(i)), None)
    except (OSError, subprocess.TimeoutExpired):
        return None


def is_tailscale(ip):
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        return False


def options():
    p = argparse.ArgumentParser(description="Show and control this laptop from an iPad, a phone or a tablet.")
    p.add_argument("--screen", type=int, default=1, help="which monitor, starting at 1")
    p.add_argument("--fps", type=int, default=30, help="most pictures per second")
    p.add_argument("--width", type=int, default=1600, help="picture width; lower is faster")
    p.add_argument("--quality", type=int, default=70, help="picture quality, 1 to 95")
    p.add_argument("--pressure", type=int, nargs="?", choices=(0, 1, 2), const=1, default=0,
                   help="the Pencil works as a pen with pressure (Windows); 2 is extra steady")
    p.add_argument("--plain", action="store_true",
                   help="don't encrypt, for an iPad or iPhone older than version 26.4, or without internet; home Wi-Fi only")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--ip", default=None, help="use this address if the printed one doesn't open")
    return p.parse_args()


def build(a, laptop, memory=None):
    """Everything the laptop side needs, from the options."""
    ip = a.ip or tailscale_ip() or lan_ip()
    try:
        if ipaddress.ip_address(ip).is_unspecified or ipaddress.ip_address(ip).is_global:
            raise ValueError
    except ValueError:
        raise SystemExit("For safety this only runs on a private address, such as 192.168.1.5.")
    certificate = None if a.plain or is_tailscale(ip) else memory and memory.certificate() or secure.Certificate()
    app = App(Screen(a.screen, a.width, a.quality), f"{'https' if certificate else 'http'}://{ip}:{a.port}", max(1, a.fps),
              is_tailscale(ip), laptop, a.pressure, certificate, memory)
    return app, ip


async def listen(app, ip, port):
    """Wait for the iPad, encrypted or as a plain website. Gives what stops it again."""
    if app.certificate:
        server = await secure.start(app, ip, port)

        async def stop():
            await asyncio.sleep(0.2)  # so that the goodbye to the iPad arrives first
            server.close()
            await asyncio.sleep(0.05)  # until the port is free again
        return stop
    server = web.Application()
    server.add_routes([web.get("/", app.page), web.get("/art/logo.png", app.icon), web.get("/ws", app.socket)])
    runner = web.AppRunner(server, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, ip, port).start()
    except BaseException:
        await runner.cleanup()
        raise
    return runner.cleanup


def main():
    a = options()
    app, ip = build(a, Terminal())

    async def run():
        stop = await listen(app, ip, a.port)
        app.announce()
        try:
            await asyncio.Event().wait()
        finally:
            await app.disconnect()
            await stop()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
