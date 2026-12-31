"""The LaPad app for Windows: a small window with the code, an Allow button and the status.

Run:  python window.py     (it takes the same options as lapad.py)
The window runs on the main thread and the server on another, so they talk through a queue.
"""
import asyncio, json, os, queue, sys, threading, time
from pathlib import Path

import lapad  # first, because it tells Windows to use real pixels
import customtkinter as ctk
import qrcode
from aiohttp import web
from PIL import Image

HERE = Path(__file__).parent
FONT = "Segoe UI"
PICTURE = {"Sharp": (1600, 70), "Faster": (1280, 55)}  # width and quality
PENCIL = {"Mouse": 0, "Pen with pressure": 1, "Extra steady pen": 2}
COLORS = {"Wine": "#a8344f", "Rose": "#a9506b", "Purple": "#7a5ba6", "Blue": "#46719f", "Gray": "#75676d"}
SAVED = Path(os.environ.get("APPDATA", Path.home())) / "LaPad" / "settings.json"


def mix(a, b, part):
    """Color a with this part of color b in it."""
    a, b = ([int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in (a, b))
    return "#" + "".join(f"{round(x + (y - x) * part):02x}" for x, y in zip(a, b))


class Look:
    """Every color in the window, worked out from Dark or Light and the app color."""

    def __init__(self, mode, color):
        main = COLORS[color]
        self.main, self.on_main, self.main_hover = main, "#fff4f6", mix(main, "#000000", 0.18)
        if mode == "Dark":
            self.back, self.side = mix("#1a1617", main, 0.03), mix("#1c1518", main, 0.10)
            self.card, self.quiet = mix("#292225", main, 0.03), mix("#382d32", main, 0.04)
            self.text, self.soft, self.strong = "#eadcdf", "#b8a6ac", mix(main, "#ffffff", 0.45)
            self.here, self.paper, self.ink = mix(self.side, main, 0.32), "#d8c9cc", "#24161b"
        else:
            self.back, self.side = mix("#efe9e8", main, 0.03), mix("#e6dcdb", main, 0.10)
            self.card, self.quiet = mix("#faf6f5", main, 0.02), mix("#e6dedd", main, 0.08)
            self.text, self.soft, self.strong = mix("#2a1d21", main, 0.08), "#5f5055", mix(main, "#000000", 0.12)
            self.here, self.paper, self.ink = mix(self.side, main, 0.24), "#ffffff", "#24161b"
        self.quiet_hover = mix(self.quiet, main, 0.25)


class Settings(dict):
    """The choices on the Settings page, kept for next time."""
    CHOICES = {"look": ("Dark", "Light"), "color": tuple(COLORS), "picture": tuple(PICTURE),
               "pencil": tuple(PENCIL)}

    def __init__(self):
        super().__init__({k: v[0] for k, v in self.CHOICES.items()})
        try:
            old = json.loads(SAVED.read_text())
            self.update({k: old[k] for k, v in self.CHOICES.items() if old.get(k) in v})
        except (OSError, ValueError, AttributeError):
            pass

    def save(self):
        try:
            SAVED.parent.mkdir(parents=True, exist_ok=True)
            SAVED.write_text(json.dumps(self))
        except OSError:
            pass  # it still works for now


class Engine:
    """Runs the server. Everything it wants to show goes to the window through the queue."""

    def __init__(self, options):
        self.options, self.events = options, queue.Queue()
        self.app = self.runner = self.ip = None
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def do(self, job):
        return asyncio.run_coroutine_threadsafe(job, self.loop)

    async def start(self):
        await self.stop()
        try:
            self.app, server, self.ip = lapad.build(self.options, self)
            if self.ip.startswith("127.") and not self.options.ip:
                return self.events.put(("problem", "No Wi-Fi", "Connect this laptop to your home Wi-Fi, then try again."))
            self.runner = web.AppRunner(server, access_log=None)
            await self.runner.setup()
            await web.TCPSite(self.runner, self.ip, self.options.port).start()
        except OSError:
            await self.stop()
            return self.events.put(("problem", "LaPad couldn't start",
                                    "It may already be open. Close the other LaPad window, then try again."))
        except (Exception, SystemExit) as e:
            await self.stop()
            return self.events.put(("problem", "LaPad couldn't start", str(e)))
        self.app.announce()

    async def stop(self):
        runner, self.runner = self.runner, None
        if self.app:
            await self.app.disconnect()
        if runner:
            await runner.cleanup()

    async def moved(self):
        """Start again if the laptop joined another Wi-Fi, because the old address stopped working."""
        a = self.app
        if self.runner and not (a.busy or a.locked or a.private or self.options.ip) and lapad.lan_ip() != self.ip:
            await self.start()

    async def unlock(self):
        self.app.unlock()

    async def disconnect(self):
        await self.app.disconnect()

    def picture(self, name):
        self.options.width, self.options.quality = PICTURE[name]
        if self.app:
            screen = self.app.screen
            screen.width, screen.quality, screen.last = *PICTURE[name], None

    def pencil(self, name):
        self.options.pressure = PENCIL[name]
        if self.app:
            self.app.pressure = PENCIL[name]

    # what lapad.App calls, in place of the Terminal
    def waiting(self, app):
        self.events.put(("waiting", app.url, app.code, app.link, app.private))

    def connected(self, who):
        self.events.put(("connected", who))

    def note(self, text):
        self.events.put(("note", text))

    def locked(self):
        self.events.put(("locked",))

    async def allow(self, who):
        answer = self.loop.create_future()

        def reply(yes):
            self.loop.call_soon_threadsafe(lambda: answer.done() or answer.set_result(yes))

        self.events.put(("ask", who, reply))
        try:
            return await asyncio.wait_for(answer, lapad.ASK_SECONDS)
        except asyncio.TimeoutError:
            return False


class Window(ctk.CTk):
    PAGES = ("Connect", "Settings", "Help")

    def __init__(self, engine):
        super().__init__()
        self.engine, self.settings = engine, Settings()
        self.state_now, self.note, self.where = ("starting",), "", "Connect"
        self.outer = None
        if self.settings["picture"] != "Sharp":  # Sharp also leaves --width and --quality as they were given
            engine.picture(self.settings["picture"])
        if self.settings["pencil"] != "Mouse":  # Mouse also leaves --pressure as it was given
            engine.pencil(self.settings["pencil"])
        self.title("LaPad")
        self.geometry("760x600")
        self.resizable(False, False)
        if sys.platform == "win32":
            self.iconbitmap(str(HERE / "lapad.ico"))
        self.protocol("WM_DELETE_WINDOW", self.leave)
        self.draw()
        engine.do(engine.start())
        self.after(50, self.listen)
        self.after(5000, self.check_wifi)

    # building blocks
    def text(self, parent, words, size, bold=False, color=None, wide=490, **more):
        return ctk.CTkLabel(parent, text=words, text_color=color or self.look.text, wraplength=wide, justify="left",
                            anchor="w", font=(FONT, size, "bold" if bold else "normal"), **more)

    def button(self, parent, words, action, main=True, **more):
        c = self.look
        paint = (c.main, c.on_main, c.main_hover) if main else (c.quiet, c.text, c.quiet_hover)
        return ctk.CTkButton(parent, text=words, command=action, corner_radius=12, font=(FONT, 15, "bold"),
                             fg_color=paint[0], text_color=paint[1], hover_color=paint[2], **{"height": 46, **more})

    def box(self, parent, title):
        card = ctk.CTkFrame(parent, fg_color=self.look.card, corner_radius=18)
        card.pack(fill="x", pady=(0, 12))
        self.text(card, title, 15, True).pack(anchor="w", padx=18, pady=(12, 6))
        return card

    def heading(self, title, words):
        self.text(self.page, title, 26, True).pack(anchor="w")
        self.text(self.page, words, 15, color=self.look.soft).pack(anchor="w", pady=(2, 18))

    def art(self, name, size, color=None):
        image = Image.open(HERE / "art" / f"{name}.png").convert("RGBA")
        if color:  # the menu pictures are white shapes, so any color can be put through them
            tinted = Image.new("RGBA", image.size, color)
            tinted.putalpha(image.getchannel("A"))
            image = tinted
        return ctk.CTkImage(image, size=(size, size))

    # the window: a menu on the left, a page on the right
    def draw(self):
        old, c = self.outer, Look(self.settings["look"], self.settings["color"])
        self.look = c
        ctk.set_appearance_mode(self.settings["look"].lower())
        self.configure(fg_color=c.back)
        self.outer = ctk.CTkFrame(self, fg_color=c.back, corner_radius=0)
        self.outer.place(x=0, y=0, relwidth=1, relheight=1)
        side = ctk.CTkFrame(self.outer, fg_color=c.side, corner_radius=0, width=200)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        name = ctk.CTkFrame(side, fg_color="transparent")
        name.pack(fill="x", padx=20, pady=(24, 22))
        ctk.CTkLabel(name, text="", image=self.art("logo", 38)).pack(side="left")
        self.text(name, "LaPad", 23, True).pack(side="left", padx=12)
        for page in self.PAGES:
            here = page == self.where
            color = c.text if here else c.soft
            ctk.CTkButton(side, text="  " + page, image=self.art(page.lower(), 20, color), anchor="w", height=44,
                          corner_radius=12, font=(FONT, 15, "bold"), text_color=color, hover_color=c.here,
                          fg_color=c.here if here else "transparent",
                          command=lambda p=page: self.go(p)).pack(fill="x", padx=14, pady=3)
        foot = ctk.CTkFrame(side, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=14, pady=18)
        kind = self.state_now[0]
        if kind == "connected":
            self.text(foot, "iPad connected", 15, True).pack(anchor="w", padx=8, pady=(0, 8))
            self.button(foot, "Disconnect", lambda: self.engine.do(self.engine.disconnect())).pack(fill="x")
        elif kind == "waiting":
            safe = "Encrypted with\nTailscale." if self.state_now[4] else "Home Wi-Fi only.\nNot encrypted."
            self.text(foot, safe, 13, color=c.soft).pack(anchor="w", padx=8)
        self.page = ctk.CTkFrame(self.outer, fg_color="transparent")
        self.page.pack(side="left", fill="both", expand=True, padx=30, pady=(24, 16))
        if self.where == "Connect":
            getattr(self, "show_" + kind)(*self.state_now[1:])
        else:
            getattr(self, "show_" + self.where.lower())()
        if old:
            self.after(300, old.destroy)  # not at once, because the button just clicked is in it

    def go(self, page):
        self.where = page
        self.draw()

    # the Connect page, one for each thing the engine can say
    def show_starting(self):
        self.heading("Starting LaPad", "One moment.")

    def show_waiting(self, url, code, link, private):
        c = self.look
        self.heading("Connect your iPad", "Point the iPad camera at the code.")
        row = ctk.CTkFrame(self.page, fg_color="transparent")
        row.pack(anchor="w")
        q = qrcode.QRCode(border=0, box_size=10)
        q.add_data(link)
        q.make(fit=True)
        image = q.make_image(fill_color=c.ink, back_color=c.paper).get_image().convert("RGB")
        card = ctk.CTkFrame(row, fg_color=c.paper, corner_radius=20)
        card.pack(side="left")
        ctk.CTkLabel(card, text="", image=ctk.CTkImage(image, size=(210, 210))).pack(padx=22, pady=22)
        words = ctk.CTkFrame(row, fg_color="transparent")
        words.pack(side="left", padx=(24, 0))
        self.text(words, "Or type it in Safari", 14, color=c.soft).pack(anchor="w")
        self.text(words, url.removeprefix("http://"), 17, True, wide=250).pack(anchor="w")
        self.text(words, "Code", 14, color=c.soft).pack(anchor="w", pady=(18, 0))
        self.text(words, f"{code[:3]} {code[3:]}", 38, True, c.strong).pack(anchor="w")
        self.text(self.page, "\u25cf  " + (self.note or "Ready and waiting"), 14, True, c.strong).pack(side="bottom", anchor="w")

    def show_ask(self, who, reply, end):
        self.heading("Let this iPad in?", f"A device at {who} has the right code. It will see and control this laptop.")
        self.text(self.page, "Only allow it if you are connecting right now.", 15, True).pack(anchor="w", pady=(0, 18))
        yes = self.button(self.page, "Allow", lambda: self.answer(reply, True), height=54)
        yes.pack(fill="x", pady=(0, 10))
        self.button(self.page, "Don't allow", lambda: self.answer(reply, False), False, height=54).pack(fill="x")
        left = self.text(self.page, "", 14, color=self.look.soft)
        left.pack(anchor="w", pady=14)
        # a click that was meant for something else must not count as a yes
        yes.configure(state="disabled")
        self.after(700, lambda: yes.winfo_exists() and yes.configure(state="normal"))
        self.count(left, end)

    def answer(self, reply, yes):
        reply(yes)
        self.attributes("-topmost", False)

    def count(self, label, end):
        if label.winfo_exists():
            label.configure(text=f"Refuses by itself in {max(0, round(end - time.monotonic()))} seconds")
            self.after(500, lambda: self.count(label, end))

    def show_connected(self, who):
        self.heading("Your iPad is connected", f"{who} can see and control this laptop.")
        ctk.CTkLabel(self.page, text="", image=self.art("logo", 190)).pack(anchor="w", pady=(4, 18))
        self.text(self.page, "You can minimize this window. Closing it disconnects the iPad.", 14, color=self.look.soft).pack(anchor="w")

    def show_problem(self, title, words):
        self.heading(title, words)
        self.button(self.page, "Try again", self.again, width=200).pack(anchor="w")

    def again(self):
        self.become("starting")
        self.engine.do(self.engine.start())

    def show_locked(self):
        self.heading("Too many wrong codes", "Someone may be guessing, so LaPad stopped taking connections.")
        self.button(self.page, "Start again", lambda: self.engine.do(self.engine.unlock()), width=200).pack(anchor="w", pady=(0, 10))
        self.button(self.page, "Close LaPad", self.leave, False, width=200).pack(anchor="w")

    # the other pages
    def show_settings(self):
        self.text(self.page, "Settings", 26, True).pack(anchor="w", pady=(0, 14))
        for title, key in (("Brightness", "look"), ("Picture on the iPad", "picture"),
                           ("Apple Pencil works as a", "pencil")):
            row = ctk.CTkFrame(self.box(self.page, title), fg_color="transparent")
            row.pack(fill="x", padx=13, pady=(0, 14))
            for name in Settings.CHOICES[key]:
                self.button(row, name, lambda k=key, n=name: self.choose(k, n), name == self.settings[key],
                            height=42).pack(side="left", expand=True, fill="x", padx=5)
        row = ctk.CTkFrame(self.box(self.page, "App color"), fg_color="transparent")
        row.pack(fill="x", padx=13, pady=(0, 14))
        for name, color in COLORS.items():
            here = name == self.settings["color"]
            ctk.CTkButton(row, text="", width=42, height=42, corner_radius=21, fg_color=color, hover_color=color,
                          border_width=4 if here else 0, border_color=self.look.text,
                          command=lambda n=name: self.choose("color", n)).pack(side="left", padx=5)

    def choose(self, key, name):
        if self.settings[key] == name:
            return
        self.settings[key] = name
        self.settings.save()
        if key in ("picture", "pencil"):
            getattr(self.engine, key)(name)
        self.draw()

    def show_help(self):
        self.text(self.page, "Help", 26, True).pack(anchor="w", pady=(0, 14))
        for title, words in (
                ("The iPad can't open the page", "Put both on the same Wi-Fi. If Windows asks about the firewall, allow Private networks."),
                ("Lines don't get thicker when I press", "In Settings choose a pen, and use a brush that supports pressure. For games choose Mouse."),
                ("It feels slow", "Choose Faster in Settings, and stay close to your Wi-Fi router."),
                ("My hand clicks things", "Turn on Pencil only in the bar on the iPad."),
                ("Stay safe", "Use home Wi-Fi only, and don't type passwords unless LaPad says it's encrypted.")):
            self.text(self.box(self.page, title), words, 14, color=self.look.soft, wide=450).pack(anchor="w", padx=18, pady=(0, 12))

    # news from the engine
    def become(self, *state):
        """Show a new state. What needs an answer opens the Connect page, the rest leaves you where you are."""
        self.state_now, self.note = state, ""
        if state[0] in ("ask", "problem", "locked"):
            self.where = "Connect"
        if state[0] != "ask":
            self.attributes("-topmost", False)
        self.draw()

    def on_ask(self, who, reply):
        self.become("ask", who, reply, time.monotonic() + lapad.ASK_SECONDS)
        self.deiconify()
        self.attributes("-topmost", True)
        self.lift()
        self.bell()

    def on_note(self, words):
        self.note = words
        if self.state_now[0] == "waiting" and self.where == "Connect":
            self.draw()

    # the clockwork
    def listen(self):
        try:
            while True:
                kind, *rest = self.engine.events.get_nowait()
                if kind in ("ask", "note"):
                    getattr(self, "on_" + kind)(*rest)
                else:
                    self.become(kind, *rest)
        except queue.Empty:
            pass
        self.after(50, self.listen)

    def check_wifi(self):
        self.engine.do(self.engine.moved())
        self.after(5000, self.check_wifi)

    def leave(self):
        self.withdraw()
        try:
            self.engine.do(self.engine.stop()).result(3)  # lets go of the mouse button too
        except Exception:
            pass
        self.destroy()


def main():
    options = lapad.options()
    if sys.platform == "win32":  # its own taskbar button and icon
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LaPad")
    Window(Engine(options)).mainloop()


if __name__ == "__main__":
    main()
