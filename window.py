"""The LaPad app for Windows: a small window with the code, an Allow button and the status.

Run:  python window.py     (it takes the same options as lapad.py)
The window runs on the main thread and the server on another, so they talk through a queue.
"""
import asyncio, json, os, queue, sys, threading, time
from pathlib import Path

import lapad  # first, because it tells Windows to use real pixels
import customtkinter as ctk
import qrcode
from PIL import Image

HERE = Path(__file__).parent
FONT = "Segoe UI"
PICTURE = {"Sharp": (1600, 70), "Faster": (1280, 55)}  # width and quality
CONNECTION = {"Encrypted": False, "Not encrypted": True}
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
        self.line, self.picked = mix(self.card, self.text, 0.11), mix(self.card, main, 0.20)  # edges, and a switch that is on
        self.track = mix(self.card, self.text, 0.24)  # behind the knob of a switch that is off


class Settings(dict):
    """The choices on the Settings page, kept for next time."""
    CHOICES = {"look": ("Dark", "Light"), "color": tuple(COLORS), "picture": tuple(PICTURE),
               "pencil": tuple(PENCIL), "connection": tuple(CONNECTION)}

    def __init__(self):
        super().__init__({k: v[0] for k, v in self.CHOICES.items()})
        try:
            old = json.loads(SAVED.read_text())
            self.update({k: old[k] for k, v in self.CHOICES.items() if old.get(k) in v})
            self["buttons"] = old.get("buttons")
        except (OSError, ValueError, AttributeError):
            pass
        self["buttons"] = lapad.tidy_buttons(self.get("buttons"))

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
        self.app = self.halt = self.ip = None  # halt stops the server
        self.sets = lapad.tidy_buttons()
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def do(self, job):
        return asyncio.run_coroutine_threadsafe(job, self.loop)

    async def start(self):
        await self.stop()
        try:
            self.app, self.ip = lapad.build(self.options, self)
            self.app.buttons = self.sets
            if self.ip.startswith("127.") and not self.options.ip:
                return self.events.put(("problem", "No Wi-Fi", "Connect this laptop to your home Wi-Fi, then try again."))
            self.halt = await lapad.listen(self.app, self.ip, self.options.port)
        except OSError:
            await self.stop()
            return self.events.put(("problem", "LaPad couldn't start",
                                    "It may already be open. Close the other LaPad window, then try again."))
        except (Exception, SystemExit) as e:
            await self.stop()
            return self.events.put(("problem", "LaPad couldn't start", str(e)))
        self.app.announce()

    async def stop(self):
        halt, self.halt = self.halt, None
        if self.app:
            await self.app.disconnect()
        if halt:
            await halt()

    async def moved(self):
        """Start again if the laptop joined another Wi-Fi, because the old address stopped working."""
        a = self.app
        if self.halt and not (a.busy or a.locked or a.private or self.options.ip) and lapad.lan_ip() != self.ip:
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

    def connection(self, name):
        self.options.plain = CONNECTION[name]
        self.do(self.start())

    def pencil(self, name):
        self.options.pressure = PENCIL[name]
        if self.app:
            self.app.pressure = PENCIL[name]

    def buttons(self, sets):
        """Show these buttons on the iPad, now and next time."""
        self.sets = lapad.tidy_buttons(sets)
        if self.app:
            self.do(self.app.set_buttons(self.sets))

    # what lapad.App calls, in place of the Terminal
    def waiting(self, app):
        self.events.put(("waiting", app.url, app.code, app.link, app.safe))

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


class Page(ctk.CTkScrollableFrame):
    """The right side of the window. It scrolls when there is too little room, so nothing is ever cut off."""

    def __init__(self, parent, look, top=0.0):
        super().__init__(parent, fg_color=look.back, corner_radius=0, scrollbar_button_color=look.back,
                         scrollbar_button_hover_color=look.back)
        self.look, self.top, self.shown = look, top, False
        self.after(60, self.check)

    def check(self):
        """Show the scroll bar only while there is something to scroll to."""
        if not self.winfo_exists():
            return
        if self.top:  # after a click that redraws the page, stay where the person was
            self._parent_canvas.yview_moveto(self.top)
            self.top = 0.0
        needed = self._parent_canvas.yview() != (0.0, 1.0)
        if needed != self.shown:
            self.shown = needed
            self.configure(scrollbar_button_color=self.look.line if needed else self.look.back,
                           scrollbar_button_hover_color=self.look.soft if needed else self.look.back)
        self.after(300, self.check)

    def spot(self):
        return self._parent_canvas.yview()[0]


class Window(ctk.CTk):
    MENU = (("", ("Dashboard",)), ("Customize", ("Buttons", "Drawing", "Appearance")), ("Support", ("Help",)))

    def __init__(self, engine):
        super().__init__()
        self.engine, self.settings = engine, Settings()
        self.state_now, self.note, self.where, self.drawn = ("starting",), "", "Dashboard", None
        self.outer = self.page = None
        self.set_now, self.picked = "Drawing", None  # on the Buttons page: which set, and which button in it
        self.own = None  # the keys of a button being made, None while none is
        engine.buttons(self.settings["buttons"])
        if self.settings["picture"] != "Sharp":  # Sharp also leaves --width and --quality as they were given
            engine.picture(self.settings["picture"])
        if self.settings["pencil"] != "Mouse":  # Mouse also leaves --pressure as it was given
            engine.pencil(self.settings["pencil"])
        if self.settings["connection"] != "Encrypted":  # Encrypted also leaves --plain as it was given
            engine.options.plain = True
        self.title("LaPad")
        zoom = self._get_window_scaling()  # Windows may show everything at 125% or 150%
        self.geometry(f"{min(1000, int(self.winfo_screenwidth() / zoom) - 40)}x"
                      f"{min(680, int(self.winfo_screenheight() / zoom) - 100)}")
        self.minsize(880, 420)
        if sys.platform == "win32":
            self.iconbitmap(str(HERE / "lapad.ico"))
        self.bind("<KeyPress>", self.heard)
        self.protocol("WM_DELETE_WINDOW", self.leave)
        self.draw()
        engine.do(engine.start())
        self.after(50, self.listen)
        self.after(5000, self.check_wifi)

    # building blocks
    def text(self, parent, words, size, bold=False, color=None, wide=490, **more):
        return ctk.CTkLabel(parent, text=words, text_color=color or self.look.text, wraplength=wide, justify="left",
                            anchor="w", font=(FONT, size, "bold" if bold else "normal"), **more)

    def flow(self, parent, words, size, bold=False, color=None, **pack):
        """Text that uses all the width there is, and wraps again when the window changes size."""
        label = self.text(parent, words, size, bold, color, wide=0, height=10)

        def fit(_):
            if not label.cget("wraplength") and label._label.winfo_reqwidth() <= label.winfo_width():
                return  # it fits on one line
            wide = max(120, int(label.winfo_width() / label._get_widget_scaling()) - 4)
            if wide != label.cget("wraplength"):
                label.configure(wraplength=wide)

        label.bind("<Configure>", fit)
        label.pack(fill="x", **pack)
        return label

    def button(self, parent, words, action, main=True, **more):
        c = self.look
        paint = (c.main, c.on_main, c.main_hover) if main else (c.quiet, c.text, c.quiet_hover)
        return ctk.CTkButton(parent, text=words, command=action, font=(FONT, 15, "bold"), fg_color=paint[0],
                             text_color=paint[1], hover_color=paint[2], **{"height": 46, "corner_radius": 10, **more})

    def card(self, parent, **more):
        return ctk.CTkFrame(parent, **{"fg_color": self.look.card, "corner_radius": 14, "border_width": 1,
                                       "border_color": self.look.line, **more})

    def box(self, parent, title):
        card = self.card(parent)
        card.pack(fill="x", pady=(0, 12))
        self.text(card, title, 15, True).pack(anchor="w", padx=18, pady=(12, 6))
        return card

    def heading(self, title, words=""):
        self.flow(self.page, title, 24, True, pady=(0, 2 if words else 14))
        if words:
            self.flow(self.page, words, 14, color=self.look.soft, pady=(0, 16))

    def art(self, name, size, color=None):
        image = Image.open(HERE / "art" / f"{name}.png").convert("RGBA")
        if color:  # the menu pictures are white shapes, so any color can be put through them
            tinted = Image.new("RGBA", image.size, color)
            tinted.putalpha(image.getchannel("A"))
            image = tinted
        return ctk.CTkImage(image, size=(size, size))

    def badge(self, parent, picture, on=False):
        c = self.look
        return ctk.CTkLabel(parent, text="", width=40, height=40, corner_radius=10, image=self.art(picture, 20, c.strong if on else c.soft),
                            fg_color=mix(c.card, c.main, 0.38) if on else c.line)

    # the window: the status on top, a menu on the left, a page on the right
    def draw(self):
        old, c = self.outer, Look(self.settings["look"], self.settings["color"])
        spot = self.page.spot() if self.page and self.drawn == self.where else 0.0
        self.look, self.drawn = c, self.where
        ctk.set_appearance_mode(self.settings["look"].lower())
        self.configure(fg_color=c.back)
        self.outer = ctk.CTkFrame(self, fg_color=c.back, corner_radius=0)
        self.outer.place(x=0, y=0, relwidth=1, relheight=1)
        if old:
            self.outer.lower()  # behind the old one until it is finished, so there is no empty moment
        self.draw_top(c)
        side = ctk.CTkFrame(self.outer, fg_color=c.side, corner_radius=0, width=210)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        for group, pages in self.MENU:
            if group:
                self.text(side, group, 13, True, c.soft).pack(anchor="w", padx=27, pady=(12, 2))
            for page in pages:
                if hasattr(self, "show_" + page.lower()):
                    self.menu_item(side, page, page == self.where)
        value, why = self.safety()
        self.text(side, f"{value}.\n{why}.", 13, color=c.soft).pack(side="bottom", anchor="w", padx=27, pady=18)
        self.page = Page(self.outer, c, spot)
        self.page.pack(side="left", fill="both", expand=True, padx=(18, 2), pady=(18, 8))
        getattr(self, "show_" + self.where.lower())()
        if old:
            self.update_idletasks()
            self.outer.lift()
            self.after(300, old.destroy)  # not at once, because the button just clicked is in it

    def draw_top(self, c):
        top = ctk.CTkFrame(self.outer, fg_color=c.side, corner_radius=0, height=58)
        top.pack(fill="x")
        top.pack_propagate(False)
        ctk.CTkLabel(top, text="", image=self.art("logo", 32)).pack(side="left", padx=(18, 10))
        self.text(top, "LaPad", 19, True).pack(side="left")
        kind = self.state_now[0]
        words = {"starting": "Starting", "waiting": "Ready", "ask": "Waiting for you", "connected": "iPad connected",
                 "locked": "Stopped"}.get(kind, "Not running")
        pill = self.card(top, fg_color=c.quiet, corner_radius=16)
        pill.pack(side="left", padx=14)
        alive = kind in ("waiting", "ask", "connected")
        self.text(pill, "\u25cf", 13, color=c.strong if alive else c.soft, height=24).pack(side="left", padx=(12, 6), pady=3)
        self.text(pill, words, 14, True, height=24).pack(side="left", padx=(0, 14), pady=3)
        if kind == "connected" and self.where != "Dashboard":
            self.button(top, "Disconnect", self.stop_ipad, height=34, width=120).pack(side="right", padx=18)

    def menu_item(self, side, page, here):
        c = self.look
        row = ctk.CTkFrame(side, fg_color="transparent", height=44)
        row.pack(fill="x", padx=(8, 12), pady=1)
        ctk.CTkFrame(row, width=3, height=22, corner_radius=1, fg_color=c.strong if here else c.side).pack(side="left", padx=(0, 4))
        ctk.CTkButton(row, text="  " + page, anchor="w", height=42, corner_radius=10, font=(FONT, 15, "bold"),
                      image=self.art(page.lower(), 20, c.strong if here else c.soft), text_color=c.text if here else c.soft,
                      hover_color=c.here, fg_color=c.here if here else "transparent",
                      command=lambda: self.go(page)).pack(side="left", fill="x", expand=True)

    def go(self, page):
        self.where, self.own, self.picked = page, None, None
        self.draw()

    def stop_ipad(self):
        self.engine.do(self.engine.disconnect())

    def safety(self):
        """What the window says about encryption: the short answer and the reason."""
        safe = self.engine.app.safe if self.engine.app else "LaPad"
        if safe:
            return "Encrypted", "With Tailscale" if safe == "Tailscale" else "Use home Wi-Fi"
        return "Not encrypted", "Home Wi-Fi only"

    # the Dashboard: what is happening now, then the status cards and quick switches
    def show_dashboard(self):
        kind, *rest = self.state_now
        getattr(self, "now_" + kind)(*rest)
        if kind in ("waiting", "connected"):
            self.status_cards(kind == "connected")
            self.switches(kind == "waiting" and rest[-1] != "Tailscale")

    def top_card(self):
        card = self.card(self.page)
        card.pack(fill="x", pady=(0, 12))
        return card

    def message(self, title, words):
        """A card with one thing to say, and room for buttons under it."""
        inside = ctk.CTkFrame(self.top_card(), fg_color="transparent")
        inside.pack(fill="x", padx=22, pady=20)
        self.flow(inside, title, 24, True)
        self.flow(inside, words, 15, color=self.look.soft, pady=(4, 14))
        return inside

    def now_starting(self):
        self.message("Starting LaPad", "One moment.")

    def now_waiting(self, url, code, link, safe):
        c, card = self.look, self.top_card()
        q = qrcode.QRCode(border=0, box_size=10)
        q.add_data(link)
        q.make(fit=True)
        image = q.make_image(fill_color=c.ink, back_color=c.paper).get_image().convert("RGB")
        paper = ctk.CTkFrame(card, fg_color=c.paper, corner_radius=14)
        paper.pack(side="left", padx=18, pady=18)
        ctk.CTkLabel(paper, text="", image=ctk.CTkImage(image, size=(168, 168))).pack(padx=16, pady=16)
        words = ctk.CTkFrame(card, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True, padx=(6, 18))
        self.flow(words, "Connect your iPad", 24, True)
        self.flow(words, "Point the iPad camera at the code." if safe == "LaPad" else
                  "Point the iPad camera at the code, or type this in Safari.", 14, color=c.soft, pady=(2, 10))
        row = ctk.CTkFrame(words, fg_color="transparent")
        row.pack(fill="x")
        # with LaPad's own encryption the address alone is not enough, because the iPad has to know the certificate
        for title, value, size, color in ((("If LaPad is still open on the iPad, type", f"{code[:3]} {code[3:]}", 34, c.strong),)
                                          if safe == "LaPad" else
                                          (("Address", url.removeprefix("http://"), 19, c.text),
                                           ("Code", f"{code[:3]} {code[3:]}", 34, c.strong))):
            part = ctk.CTkFrame(row, fg_color="transparent")
            part.pack(side="left", anchor="n", padx=(0, 30))
            self.text(part, title, 13, color=c.soft, height=20).pack(anchor="w")
            self.text(part, value, size, True, color, height=42).pack(anchor="w")
        if self.note:
            self.flow(words, self.note, 14, True, c.strong, pady=(8, 0))

    def now_ask(self, who, reply, end):
        inside = self.message("Let this iPad in?", f"A device at {who} has the right code. It will see and control this laptop.")
        self.flow(inside, "Only allow it if you are connecting right now.", 15, True, pady=(0, 16))
        yes = self.button(inside, "Allow", lambda: self.answer(reply, True), height=54)
        yes.pack(fill="x", pady=(0, 10))
        self.button(inside, "Don't allow", lambda: self.answer(reply, False), False, height=54).pack(fill="x")
        left = self.text(inside, "", 14, color=self.look.soft)
        left.pack(anchor="w", pady=(12, 0))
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

    def now_connected(self, who):
        card = self.top_card()
        ctk.CTkLabel(card, text="", image=self.art("logo", 112)).pack(side="left", padx=18, pady=18)
        words = ctk.CTkFrame(card, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True, padx=(4, 18))
        self.flow(words, "Your iPad is connected", 24, True)
        self.flow(words, "It can see and control this laptop. You can minimize this window, but closing it disconnects the iPad.",
                  14, color=self.look.soft, pady=(2, 12))
        self.button(words, "Disconnect", self.stop_ipad, height=42, width=140).pack(anchor="w")

    def now_problem(self, title, words):
        self.button(self.message(title, words), "Try again", self.again, width=200).pack(anchor="w")

    def again(self):
        self.become("starting")
        self.engine.do(self.engine.start())

    def now_locked(self):
        inside = self.message("Too many wrong codes", "Someone may be guessing, so LaPad stopped taking connections.")
        self.button(inside, "Start again", lambda: self.engine.do(self.engine.unlock()), width=200).pack(anchor="w", pady=(0, 10))
        self.button(inside, "Close LaPad", self.leave, False, width=200).pack(anchor="w")

    def status_cards(self, connected):
        c, row = self.look, ctk.CTkFrame(self.page, fg_color="transparent")
        row.pack(fill="x", pady=(0, 12))
        pencil = {"Mouse": ("Mouse", "Best for games"), "Pen with pressure": ("Pen", "With pressure"),
                  "Extra steady pen": ("Steady pen", "With pressure")}[self.settings["pencil"]]
        for i, (picture, title, value, more) in enumerate((
                ("ipad", "iPad", "Connected" if connected else "Not connected", self.state_now[1] if connected else "Waiting for a scan"),
                ("lock", "Connection", *self.safety()),
                ("picture", "Picture", self.settings["picture"], f"Up to {self.engine.options.width} wide"),
                ("drawing", "Pencil", *pencil))):
            row.grid_columnconfigure(i, weight=1, uniform="card")
            card = self.card(row)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 5, 0 if i == 3 else 5))
            self.text(card, "  " + title, 13, True, c.soft, image=self.art(picture, 16, c.soft), compound="left",
                      height=20).pack(anchor="w", padx=14, pady=(12, 4))
            self.text(card, value, 17, True, c.strong if connected and i == 0 else c.text, height=24).pack(anchor="w", padx=14)
            self.text(card, more, 13, color=c.soft, height=20).pack(anchor="w", padx=14, pady=(0, 12))

    def switches(self, encryption):
        """Changing the encryption starts the server again, so that one is only offered while nobody is connected."""
        c, pencil = self.look, self.settings["pencil"]
        safe = self.settings["connection"] == "Encrypted"
        lock = (("lock", "Encryption", "Turn off only for an iPad older than iPadOS 26.4, or without internet", safe,
                 "connection", "Encrypted", "Not encrypted"),)
        grid = ctk.CTkFrame(self.box(self.page, "Quick switches"), fg_color="transparent")
        grid.pack(fill="x", padx=13, pady=(0, 13))
        for i, (picture, title, words, on, key, yes, no) in enumerate((
                ("drawing", "Pen pressure", "Press harder for thicker lines", pencil != "Mouse", "pencil", "Pen with pressure", "Mouse"),
                ("steady", "Extra steady", "Smooths shaky lines", pencil == "Extra steady pen", "pencil", "Extra steady pen", "Pen with pressure"),
                ("faster", "Faster picture", "Less sharp, less lag", self.settings["picture"] == "Faster", "picture", "Faster", "Sharp"),
                ("moon", "Dark window", "Easier on your eyes", self.settings["look"] == "Dark", "look", "Dark", "Light"),
                *(lock if encryption else ()))):
            grid.grid_columnconfigure(i % 2, weight=1, uniform="switch")
            tile = self.card(grid, fg_color=c.picked if on else c.quiet, border_color=c.main if on else c.line, corner_radius=12)
            tile.grid(row=i // 2, column=i % 2, sticky="nsew", padx=5, pady=5)
            self.badge(tile, picture, on).pack(side="left", padx=(12, 10), pady=11)
            switch = ctk.CTkSwitch(tile, text="", width=46, switch_width=44, switch_height=24, border_width=0, progress_color=c.main,
                                   fg_color=c.track, button_color=c.on_main if on else c.soft, button_hover_color=c.on_main,
                                   command=lambda k=key, n=no if on else yes: self.choose(k, n))
            if on:
                switch.select()
            switch.pack(side="right", padx=(6, 12))
            words_side = ctk.CTkFrame(tile, fg_color="transparent")
            words_side.pack(side="left", fill="x", expand=True)
            self.text(words_side, title, 15, True, height=22).pack(anchor="w")
            self.flow(words_side, words, 13, color=c.soft)

    # the other pages
    def choices(self, title, key):
        row = ctk.CTkFrame(self.box(self.page, title), fg_color="transparent")
        row.pack(fill="x", padx=13, pady=(0, 14))
        for name in Settings.CHOICES[key]:
            self.button(row, name, lambda n=name: self.choose(key, n), name == self.settings[key],
                        height=42).pack(side="left", expand=True, fill="x", padx=5)

    def show_drawing(self):
        self.heading("Drawing", "How the Apple Pencil and the picture on the iPad work.")
        self.choices("Apple Pencil works as a", "pencil")
        self.choices("Picture on the iPad", "picture")

    def show_appearance(self):
        self.heading("Appearance", "How this window looks.")
        self.choices("Brightness", "look")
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
        if key in ("picture", "pencil", "connection"):
            getattr(self.engine, key)(name)
        self.focus_set()  # the switch that was clicked is about to go away
        self.draw()

    # the Buttons page
    def show_buttons(self):
        chosen = self.settings["buttons"][self.set_now]
        self.heading("Buttons", "What the bar on the iPad shows. Each set has its own buttons.")
        row = ctk.CTkFrame(self.page, fg_color="transparent")
        row.pack(fill="x", pady=(0, 12))
        for name in lapad.SETS:
            self.button(row, name, lambda n=name: self.pick_set(n), name == self.set_now, height=40).pack(
                side="left", expand=True, fill="x", padx=(0, 10) if name == "Drawing" else 0)
        self.chips(self.box(self.page, f"Your {self.set_now.lower()} buttons ({len(chosen)} of {lapad.MAX_BUTTONS})"),
                   [(name, i == self.picked, lambda i=i: self.pick(i)) for i, (name, _) in enumerate(chosen)])
        if self.own is not None:
            return self.show_own()
        row = ctk.CTkFrame(self.page, fg_color="transparent")
        row.pack(fill="x", pady=(0, 12))
        if self.picked is None:
            self.text(row, "Click a button to move or remove it.", 14, color=self.look.soft, height=36).pack(side="left")
            self.button(row, "Start over", self.start_over, False, width=110, height=36).pack(side="right")
        else:
            name, keys = chosen[self.picked]
            self.text(row, f"{name}  presses  {self.spell(keys)}", 14, True, height=36).pack(side="left")
            for words, action in (("Remove", self.remove), ("\u2192", lambda: self.shift(1)), ("\u2190", lambda: self.shift(-1))):
                self.button(row, words, action, False, width=90 if action == self.remove else 46, height=36).pack(side="right", padx=(8, 0))
        full, used = len(chosen) >= lapad.MAX_BUTTONS, {keys for _, keys in chosen}
        card = self.box(self.page, "This set is full. Remove a button to add another" if full else "Click to add")
        if not full:
            self.chips(card, [("Make my own", True, self.begin_own)]
                       + [(name, False, lambda n=name, k=keys: self.add(n, k)) for name, keys, *_ in lapad.READY if keys not in used])

    def chips(self, parent, items, across=7):
        grid = ctk.CTkFrame(parent, fg_color="transparent")
        grid.pack(fill="x", padx=12, pady=(0, 12))
        for i in range(across):
            grid.columnconfigure(i, weight=1, uniform="chips")
        column = 0
        for name, here, action in items:
            wide = 2 if len(name) > lapad.MAX_NAME else 1
            chip = self.button(grid, name, action, here, height=38, width=10)
            chip.configure(font=(FONT, 13, "bold"))
            chip.grid(row=column // across, column=column % across, columnspan=wide, sticky="ew", padx=3, pady=3)
            column += wide

    @staticmethod
    def spell(keys):
        return " + ".join({"plus": "+", "minus": "-", "esc": "Esc"}.get(k, k.capitalize()) for k in keys.split("+"))

    def pick_set(self, name):
        self.set_now, self.picked, self.own = name, None, None
        self.draw()

    def pick(self, i):
        self.picked, self.own = None if i == self.picked else i, None
        self.draw()

    def change(self, buttons):
        self.settings["buttons"] = lapad.tidy_buttons({**self.settings["buttons"], self.set_now: buttons})
        self.settings.save()
        self.engine.buttons(self.settings["buttons"])
        self.draw()

    def add(self, name, keys):
        self.own = None
        self.change(self.settings["buttons"][self.set_now] + [[name, keys]])

    def remove(self):
        buttons, i = list(self.settings["buttons"][self.set_now]), self.picked
        self.picked = None
        self.change(buttons[:i] + buttons[i + 1:])

    def shift(self, by):
        buttons = list(self.settings["buttons"][self.set_now])
        to = max(0, min(len(buttons) - 1, self.picked + by))
        buttons.insert(to, buttons.pop(self.picked))
        self.picked = to
        self.change(buttons)

    def start_over(self):
        self.change(lapad.tidy_buttons()[self.set_now])

    # a button with keys of your own
    def begin_own(self):
        self.own, self.picked = "", None
        self.draw()
        self.focus_set()

    def show_own(self):
        card = self.box(self.page, "Make my own")
        self.own_words = self.flow(card, "1. Press the keys now, on this laptop's keyboard.", 15, padx=18)
        self.flow(card, "One key, with or without Ctrl and Shift. Alt and the Windows key are blocked, to keep your laptop safer.",
                  13, color=self.look.soft, padx=18, pady=(2, 10))
        self.flow(card, f"2. Give it a short name, up to {lapad.MAX_NAME} letters.", 15, padx=18)
        self.own_name = ctk.CTkEntry(card, height=40, corner_radius=12, font=(FONT, 15), border_width=0,
                                     fg_color=self.look.quiet, text_color=self.look.text)
        self.own_name.pack(fill="x", padx=18, pady=(6, 12))
        self.own_name.bind("<Return>", lambda _: self.finish_own())
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(0, 16))
        self.button(row, "Add", self.finish_own, height=40, width=120).pack(side="left")
        self.button(row, "Cancel", lambda: self.pick_set(self.set_now), False, height=40, width=120).pack(side="left", padx=10)

    NAMES = {"Escape": "esc", "Return": "enter", "KP_Enter": "enter", "BackSpace": "backspace", "Prior": "pageup",
             "Next": "pagedown", "bracketleft": "[", "bracketright": "]", "semicolon": ";", "apostrophe": "'",
             "quoteright": "'", "comma": ",", "period": ".", "slash": "/", "backslash": "\\", "grave": "`",
             "quoteleft": "`", "equal": "plus", "KP_Add": "plus", "KP_Subtract": "minus",
             "Shift_L": "shift", "Shift_R": "shift", "Control_L": "ctrl", "Control_R": "ctrl"}
    # what Windows calls the keys that give another character with Shift
    CODES = {0xBA: ";", 0xBB: "plus", 0xBC: ",", 0xBD: "minus", 0xBE: ".", 0xBF: "/", 0xC0: "`", 0xDB: "[", 0xDC: "\\",
             0xDD: "]", 0xDE: "'", **{n: chr(n) for n in range(0x30, 0x3A)}}

    def heard(self, event):
        """A key pressed on the laptop while a button is being made."""
        if self.where != "Buttons" or self.own is None or "entry" in str(self.focus_get()):
            return None
        key = self.NAMES.get(event.keysym, event.keysym.lower())
        if key not in lapad.KEY and key not in lapad.HOLD and sys.platform == "win32":
            key = self.CODES.get(event.keycode, key)
        alt = event.state & (0x20000 if sys.platform == "win32" else 0x8)
        held = [name for name, bit in (("ctrl", 0x4), ("shift", 0x1)) if event.state & bit and name != key]
        if key in lapad.HOLD and held:
            return "break"  # Ctrl and Shift are both down, and the key itself is still to come
        keys = None if alt else lapad.tidy_keys("+".join(held + [key]))
        if keys:
            self.own = keys
            self.own_words.configure(text=f"1. It will press  {self.spell(keys)}", text_color=self.look.strong)
        else:
            self.own = ""
            self.own_words.configure(text="1. That one isn't allowed. Try other keys.", text_color=self.look.strong)
        return "break"

    def finish_own(self):
        name = self.own_name.get().strip()
        if not self.own:
            self.own_words.configure(text="1. First press the keys, on this laptop's keyboard.", text_color=self.look.strong)
            return self.focus_set()
        if any(self.own == keys for _, keys in self.settings["buttons"][self.set_now]):
            return self.own_words.configure(text="1. This set already has a button for that.", text_color=self.look.strong)
        self.add(name or self.spell(self.own).replace(" ", ""), self.own)

    def show_help(self):
        self.heading("Help")
        for picture, title, words in (
                ("wifi", "The iPad can't open the page", "Put both on the same Wi-Fi, and check that the iPad has internet and iPadOS 26.4 or newer. "
                 "If not, turn off Encryption on the Dashboard. If Windows asks about the firewall, allow Private networks."),
                ("drawing", "Lines don't get thicker when I press", "Turn on Pen pressure, and use a brush that supports it. For games, turn it off."),
                ("faster", "It feels slow", "Turn on Faster picture, and stay close to your Wi-Fi router."),
                ("hand", "My hand clicks things", "Turn on Pencil only in the bar on the iPad."),
                ("lock", "Stay safe", "Use home Wi-Fi only, and don't type passwords unless LaPad says it's encrypted.")):
            card = self.card(self.page)
            card.pack(fill="x", pady=(0, 10))
            self.badge(card, picture, True).pack(side="left", padx=(16, 14), pady=14)
            side = ctk.CTkFrame(card, fg_color="transparent")
            side.pack(side="left", fill="x", expand=True, padx=(0, 16), pady=12)
            self.flow(side, title, 15, True)
            self.flow(side, words, 14, color=self.look.soft, pady=(3, 0))

    # news from the engine
    def become(self, *state):
        """Show a new state. What needs an answer opens the Dashboard, the rest leaves you where you are."""
        self.state_now, self.note = state, ""
        if state[0] in ("ask", "problem", "locked"):
            self.where = "Dashboard"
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
        if self.state_now[0] == "waiting" and self.where == "Dashboard":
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
