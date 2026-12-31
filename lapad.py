"""LaPad: see your laptop on your iPad and control it with Apple Pencil.

Run:  python lapad.py
Then open the address it prints in Safari on the iPad (same Wi-Fi).
"""
import argparse, asyncio, hmac, io, ipaddress, json, os, queue, secrets, socket, subprocess, sys, threading, time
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

PAGE = Path(__file__).with_name("ipad.html")
MAX_WRONG = 5      # wrong codes before a new one is made
MAX_ROUNDS = 3     # new codes before the program gives up and closes
MAX_WAITING = 4    # devices that may be at the code screen at once
IDLE = 30 * 60     # seconds without a touch before the iPad is disconnected
IN_FLIGHT = 2      # frames sent but not drawn yet; low keeps the delay low

# The iPad can only press these keys, nothing else
K = keyboard.Key
KEYS = {"esc": K.esc, "enter": K.enter, "space": K.space, "tab": K.tab, "backspace": K.backspace,
        "up": K.up, "down": K.down, "left": K.left, "right": K.right,
        "undo": (K.cmd if sys.platform == "darwin" else K.ctrl, "z")}


class Screen:
    """Takes pictures of one monitor. mss must stay on one thread, so it gets its own."""

    def __init__(self, index, width, quality):
        self.index, self.width, self.quality = index, width, quality
        self.pool = ThreadPoolExecutor(1)
        self.grabber = None
        self.last = None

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
        self.index, self.last = self.index % self.count + 1, None
        return self._open()

    def _shot(self, force):
        area = self._open()
        raw = self.grabber.grab(area)
        if not force and raw.raw == self.last:
            return None  # nothing moved, so send nothing
        self.last = raw.raw
        image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        if image.width > self.width:
            image = image.resize((self.width, round(image.height * self.width / image.width)), Image.BILINEAR)
        out = io.BytesIO()
        image.save(out, "JPEG", quality=self.quality)
        return out.getvalue()

    def run(self, fn, *args):
        return asyncio.get_running_loop().run_in_executor(self.pool, fn, *args)

    async def area(self):
        return await self.run(self._open)

    async def next(self):
        return await self.run(self._next)

    async def shot(self, force=False):
        return await self.run(self._shot, force)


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


class Hands:
    """Turns messages from the iPad into mouse and key presses."""

    def __init__(self, area):
        self.area, self.mouse, self.keys, self.held = area, mouse.Controller(), keyboard.Controller(), None
        self.real_move = windows_mover() if sys.platform == "win32" else None

    def move(self, x, y):
        a = self.area
        x, y = min(1, max(0, float(x))), min(1, max(0, float(y)))
        x, y = a["left"] + round(x * (a["width"] - 1)), a["top"] + round(y * (a["height"] - 1))
        if not (self.real_move and self.real_move(x, y)):
            self.mouse.position = (x, y)

    def release(self):
        if self.held:
            self.mouse.release(self.held)
            self.held = None

    def handle(self, m):
        kind = m.get("t")
        if kind in ("move", "down", "up"):
            self.move(m["x"], m["y"])
        elif kind == "path":  # every point the Pencil passed through since the last message
            for x, y in m["p"]:
                self.move(x, y)
        if kind == "down":
            self.release()
            self.held = mouse.Button.right if m.get("right") else mouse.Button.left
            self.mouse.press(self.held)
        elif kind in ("up", "cancel"):
            self.release()
        elif kind == "scroll":
            self.mouse.scroll(0, max(-5, min(5, int(m["dy"]))))
        elif kind == "key" and m.get("k") in KEYS:
            combo = KEYS[m["k"]]
            combo = combo if isinstance(combo, tuple) else (combo,)
            for k in combo:
                self.keys.press(k)
            time.sleep(0.03)  # games miss presses that are too short
            for k in reversed(combo):
                self.keys.release(k)


class Laptop:
    """Asks the person at the laptop. No answer, or no keyboard to answer with, means no."""

    def __init__(self):
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in sys.stdin or ():
            self.lines.put(line.strip().lower())

    async def allow(self, who, seconds=30):
        while not self.lines.empty():
            self.lines.get()  # an old key press must not count as a yes
        print(f"\a\n  {who} has the right code. Let it see and control this laptop?")
        print("  Type y and press Enter to allow, or just Enter to refuse: ", end="", flush=True)
        stop = time.monotonic() + seconds
        while time.monotonic() < stop:
            if not self.lines.empty():
                return self.lines.get() in ("y", "yes")
            await asyncio.sleep(0.1)
        print("\n  No answer, so it was refused.", flush=True)
        return False


class App:
    def __init__(self, screen, url, fps, private):
        self.screen, self.url, self.fps, self.private = screen, url, fps, private
        self.busy, self.waiting, self.rounds, self.laptop = False, 0, 0, Laptop()
        self.new_code()

    def new_code(self):
        self.code, self.wrong = f"{secrets.randbelow(10**6):06d}", 0

    def announce(self):
        print(f"\n  On your iPad, open:  {self.url}\n  Code:                {self.code}\n")
        try:
            import qrcode
            q = qrcode.QRCode(border=2)
            q.add_data(f"{self.url}/#{self.code}")
            q.print_ascii(invert=True)
            print("  Or scan this with the iPad camera.")
        except Exception:
            pass
        print("  Encrypted with Tailscale." if self.private else
              "  NOT ENCRYPTED: use your home Wi-Fi only. See Safety in README.md.")
        print("  Press Ctrl+C here to stop.\n", flush=True)

    def guess(self, given):
        """Right or wrong is counted at once, so many guesses at the same moment gain nothing."""
        if hmac.compare_digest(given.encode(), self.code.encode()):
            return True
        self.wrong += 1
        if self.wrong >= MAX_WRONG:
            self.rounds += 1
            if self.rounds >= MAX_ROUNDS:
                print("\n  Too many wrong codes. Someone may be guessing, so this program has closed.", flush=True)
                os._exit(1)
            print("\n  Too many wrong codes, so here is a new one.")
            self.new_code()
            self.announce()
        return False

    async def refuse(self, ws, why):
        await ws.send_json({"t": "no", "why": why})
        await ws.close()
        return ws

    async def page(self, _):
        return web.FileResponse(PAGE, headers={
            "Cache-Control": "no-store", "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            f"connect-src {self.url.replace('http', 'ws', 1)}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})

    async def socket(self, request):
        # Only the page this program serves may connect, not some other website open on the same device
        if request.headers.get("Origin") != self.url or "http://" + request.host != self.url:
            raise web.HTTPForbidden()
        if self.busy or self.waiting >= MAX_WAITING:
            raise web.HTTPServiceUnavailable()
        self.waiting += 1
        try:
            ws = web.WebSocketResponse(heartbeat=5, max_msg_size=4096, compress=False)
            await ws.prepare(request)
            try:
                hello = await ws.receive_json(timeout=10)
                given = str(hello.get("code", ""))[:20]
            except Exception:
                await ws.close()
                return ws
            if not self.guess(given):
                await asyncio.sleep(1)
                return await self.refuse(ws, "That code didn't match. Check the laptop.")
            if self.busy:
                return await self.refuse(ws, "Another device is already connected.")
            self.busy = True
            self.new_code()  # each code works once
            try:
                allowed = await self.laptop.allow(request.remote)
            except BaseException:
                self.busy = False
                raise
            if not allowed or ws.closed:
                self.busy = False
                print("  Refused.", flush=True)
                self.announce()
                return await self.refuse(ws, "The laptop didn't allow it. Use the new code to try again.")
        finally:
            self.waiting -= 1
        self.rounds = 0
        print("iPad connected.", flush=True)
        hands = sender = None
        try:
            hands = Hands(await self.screen.area())
            room = asyncio.Semaphore(IN_FLIGHT)
            await ws.send_json({"t": "ok", "screens": self.screen.count})
            sender = asyncio.create_task(self.send(ws, room))
            touched = time.monotonic()
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    m = json.loads(msg.data)
                    if m.get("t") == "drawn":
                        if room._value < IN_FLIGHT:
                            room.release()
                    else:
                        touched = time.monotonic()
                        if m.get("t") == "screen":
                            hands.release()
                            hands.area = await self.screen.next()
                        else:
                            hands.handle(m)
                except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                    pass
                if time.monotonic() - touched > IDLE:
                    print("Nobody touched the iPad for a while.")
                    break
        finally:
            if hands:
                hands.release()  # never leave the mouse button stuck down
            if sender:
                sender.cancel()
            self.busy = False
            print("iPad disconnected.", flush=True)
            self.announce()
        return ws

    async def send(self, ws, room):
        first = True
        try:
            while not ws.closed:
                start = time.perf_counter()
                await room.acquire()
                data = await self.screen.shot(first)
                if data:
                    first = False
                    await ws.send_bytes(data)
                else:
                    room.release()
                await asyncio.sleep(max(0.004, 1 / self.fps - (time.perf_counter() - start)))
        except (ConnectionError, asyncio.CancelledError):
            pass
        except Exception as e:
            print("The screen could not be captured:", e, flush=True)
            await ws.close()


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
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5).stdout.split()
        return next((i for i in out if is_tailscale(i)), None)
    except (OSError, subprocess.TimeoutExpired):
        return None


def is_tailscale(ip):
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        return False


def main():
    p = argparse.ArgumentParser(description="Show and control this laptop from an iPad.")
    p.add_argument("--screen", type=int, default=1, help="which monitor, starting at 1")
    p.add_argument("--fps", type=int, default=30, help="most pictures per second")
    p.add_argument("--width", type=int, default=1600, help="picture width; lower is faster")
    p.add_argument("--quality", type=int, default=70, help="picture quality, 1 to 95")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--ip", default=None, help="use this address if the printed one doesn't open")
    a = p.parse_args()
    ip = a.ip or tailscale_ip() or lan_ip()
    try:
        if ipaddress.ip_address(ip).is_unspecified or ipaddress.ip_address(ip).is_global:
            raise ValueError
    except ValueError:
        raise SystemExit("For safety this only runs on a private address, such as 192.168.1.5.")
    app = App(Screen(a.screen, a.width, a.quality), f"http://{ip}:{a.port}", max(1, a.fps), is_tailscale(ip))
    server = web.Application()
    server.add_routes([web.get("/", app.page), web.get("/ws", app.socket)])
    app.announce()
    web.run_app(server, host=ip, port=a.port, print=None, access_log=None)


if __name__ == "__main__":
    main()
