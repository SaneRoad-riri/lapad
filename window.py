"""The LaPad app for Windows: a small window with the code, an Allow button and the status.

Run:  python window.py     (it takes the same options as lapad.py)
The window runs on the main thread and the server on another, so they talk through a queue.
"""
import asyncio, functools, json, os, queue, re, ssl, sys, threading, time, webbrowser
from pathlib import Path

import lapad  # first, because it tells Windows to use real pixels
import memory
import aiohttp
import certifi
import customtkinter as ctk
from customtkinter.windows.widgets.core_widget_classes import CTkBaseClass
import qrcode
from PIL import Image, ImageDraw

HERE = Path(__file__).parent
FONT = "Segoe UI"
PICTURE = {"Sharp": (1600, 70), "Faster": (1280, 55)}  # width and quality
CONNECTION = {"Encrypted": False, "Not encrypted": True}
PENCIL = {"Mouse": 0, "Pen with pressure": 1, "Extra steady pen": 2}
# the main color, and for some a color for the backgrounds with how much of it they get, and one for highlights
THEMES = {"Wine": ("#a8344f", None, 0, None), "Rose": ("#a9506b", None, 0, None), "Purple": ("#8a68bd", "#6b45a8", 1.0, None),
          "Blue": ("#4a78ab", "#2f5f98", 0.9, None), "Matcha": ("#84a05f", "#4f8a3c", 1.25, None), "Gray": ("#75676d", None, 0, None),
          "Pastel": ("#e0a9c0", "#8474c4", 1.0, "#bfb2ea"), "Cat": ("#d08a4e", "#a8703c", 0.8, "#efbe8c")}
PAINTED = ("fg_color", "bg_color", "text_color", "hover_color", "border_color", "button_color", "button_hover_color", "progress_color")
RELEASES = "https://github.com/SaneRoad-riri/lapad/releases"
NEWS = "https://api.github.com/repos/SaneRoad-riri/lapad/releases?per_page=20"  # "latest" would leave out the beta versions
NEWS_HOURS = 12
SAVED = Path(os.environ.get("APPDATA", Path.home())) / "LaPad" / "settings.json"
DEVICES = SAVED.with_name("devices.dat")


def mix(a, b, part):
    """Color a with this part of color b in it."""
    a, b = ([int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in (a, b))
    return "#" + "".join(f"{round(x + (y - x) * part):02x}" for x, y in zip(a, b))


def contrast(a, b):
    """How well color a reads on color b, from 1 to 21, as the WCAG rules count it."""
    def light(color):
        parts = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
        return sum(w * (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4) for w, p in zip((0.2126, 0.7152, 0.0722), parts))
    low, high = sorted((light(a), light(b)))
    return (high + 0.05) / (low + 0.05)


def number(tag):
    """v1.8.0 as (1, 8, 0), or nothing for any other kind of name."""
    found = re.fullmatch(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})", str(tag))
    return tuple(map(int, found.groups())) if found else ()


class Tone(str):
    """A color that knows what it is for, such as card or text, so that a new theme can replace it later."""


class Look:
    """Every color in the window, worked out from Dark or Light and the theme."""

    def __init__(self, mode, color):
        main, hue, much, strong = THEMES[color]
        self.main, self.main_hover = main, mix(main, "#000000", 0.18)
        self.on_main = "#fff4f6" if contrast("#fff4f6", main) > 3 else "#241a20"
        if mode == "Dark":
            self.back, self.side = mix("#1a1617", main, 0.03), mix("#1c1518", main, 0.10)
            self.card, self.quiet = mix("#292225", main, 0.03), mix("#382d32", main, 0.04)
            self.text, self.soft, self.strong = "#eadcdf", "#b8a6ac", mix(main, "#ffffff", 0.45)
            if hue:
                self.back, self.side = mix("#151416", hue, 0.09 * much), mix("#17151a", hue, 0.19 * much)
                self.card, self.quiet = mix("#232126", hue, 0.13 * much), mix("#312f35", hue, 0.17 * much)
                self.text, self.soft = mix("#eeebee", hue, 0.07), mix("#b9b4bb", hue, 0.10)
                self.strong = strong or self.strong
            self.here, self.paper, self.ink = mix(self.side, main, 0.32), "#d8c9cc", "#24161b"
        else:
            self.back, self.side = mix("#efe9e8", main, 0.03), mix("#e6dcdb", main, 0.10)
            self.card, self.quiet = mix("#faf6f5", main, 0.02), mix("#e6dedd", main, 0.08)
            self.text, self.soft, self.strong = mix("#2a1d21", main, 0.08), "#5f5055", mix(main, "#000000", 0.12)
            if hue:
                self.back, self.side = mix("#edeaec", hue, 0.09 * much), mix("#e4e0e3", hue, 0.18 * much)
                self.card, self.quiet = mix("#f8f6f7", hue, 0.04 * much), mix("#e6e2e5", hue, 0.12 * much)
                self.text, self.soft = mix("#221f24", hue, 0.10), mix("#57525a", hue, 0.10)
            while contrast(self.strong, self.side) < 4.5:  # a pale theme needs darker words here
                self.strong = mix(self.strong, "#000000", 0.08)
            self.here, self.paper, self.ink = mix(self.side, main, 0.24), "#ffffff", "#24161b"
        self.quiet_hover = mix(self.quiet, main, 0.25)
        self.line, self.picked = mix(self.card, self.text, 0.11), mix(self.card, main, 0.20)  # edges, and a switch that is on
        self.track = mix(self.card, self.text, 0.24)  # behind the knob of a switch that is off
        for role, color in list(vars(self).items()):
            tone = Tone(color)
            tone.role = role
            setattr(self, role, tone)

    @staticmethod
    def for_ipad(color, hand):
        """What the iPad page wears. It stays dark there, so that the picture of the laptop stands out."""
        c, paint = Look("Dark", color), {}
        if color != "Wine":  # that one is built into the page
            paint = {"back": c.back, "side": c.side, "card": c.quiet, "here": mix(c.side, c.main, 0.45), "main": c.main, "on": c.on_main,
                     "text": c.text, "soft": c.soft, "strong": c.strong, "field": mix(c.back, "#000000", 0.35), "edge": mix(c.quiet, c.main, 0.35)}
        return {"hand": hand, "cat": color == "Cat", "paint": paint}


def put(widget, **wanted):
    """Change a widget only where it really differs, because every change makes Windows draw it again."""
    now = getattr(widget, "last_put", {})
    changed = {k: v for k, v in wanted.items() if k not in now or now[k] != v}
    widget.last_put = {**now, **wanted}
    if changed:
        widget.configure(**changed)


class Settings(dict):
    """The choices on the Settings page, kept for next time."""
    CHOICES = {"look": ("Dark", "Light"), "color": tuple(THEMES), "picture": tuple(PICTURE),
               "hand": ("Right", "Left"), "news": ("On", "Off"),
               "pencil": tuple(PENCIL), "connection": tuple(CONNECTION)}

    def __init__(self):
        super().__init__({k: v[0] for k, v in self.CHOICES.items()}, skip="")
        try:
            old = json.loads(SAVED.read_text())
            self.update({k: old[k] for k, v in self.CHOICES.items() if old.get(k) in v})
            self["buttons"], self["skip"] = old.get("buttons"), str(old.get("skip", ""))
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
        self.sets, self.look, self.memory = lapad.tidy_buttons(), {}, memory.Memory(DEVICES)
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def do(self, job):
        return asyncio.run_coroutine_threadsafe(job, self.loop)

    async def start(self):
        await self.stop()
        try:
            self.app, self.ip = lapad.build(self.options, self, self.memory)
            self.app.buttons, self.app.look = self.sets, self.look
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
            await self.app.disconnect(closing=True)
        if halt:
            await halt()

    async def moved(self):
        """Start again if the laptop joined another Wi-Fi, because the old address stopped working."""
        a = self.app
        if self.halt and not (a.busy or a.locked or a.private or self.options.ip) and lapad.lan_ip() != self.ip:
            await self.start()
        elif self.halt and not (a.busy or a.locked) and a.freshen():
            a.announce()  # the code to scan has the new certificate in it

    async def unlock(self):
        self.app.unlock()

    async def disconnect(self):
        await self.app.disconnect()

    async def forget(self, name):
        """One remembered device, or all of them if there is no name."""
        try:
            await self.app.forget(name) if self.app else self.memory.forget(name)
        except OSError:
            self.events.put(("unsaved",))
        self.events.put(("devices",))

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
        self.dress()

    def wear(self, look):
        """Show this theme and layout on the iPad, now and next time."""
        self.look = look
        self.dress()

    def dress(self):
        if self.app:
            self.do(self.app.dress(self.sets, self.look))

    async def news(self):
        """Ask GitHub if there is a newer LaPad. It only looks: nothing is downloaded, and nothing about you is sent."""
        try:
            trust = ssl.create_default_context()
            trust.load_verify_locations(certifi.where())
            async with aiohttp.ClientSession(trust_env=True, timeout=aiohttp.ClientTimeout(total=20)) as web:
                async with web.get(NEWS, ssl=trust, headers={"User-Agent": "LaPad", "Accept": "application/vnd.github+json"}) as answer:
                    answer.raise_for_status()
                    found = await answer.json()
            newest = max((number(one.get("tag_name")) for one in found if not one.get("draft")), default=())
            if newest > number(lapad.VERSION):
                self.events.put(("news", newest))
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, AttributeError, TypeError):
            pass  # no internet, or GitHub is busy. It asks again later

    # what lapad.App calls, in place of the Terminal
    def waiting(self, app):
        self.events.put(("waiting", app.url, app.code, app.link, app.safe))

    def connected(self, who, silent=False):
        self.events.put(("connected", who))
        if silent:
            self.events.put(("silent",))

    def note(self, text):
        self.events.put(("note", text))

    def locked(self):
        self.events.put(("locked",))

    async def allow(self, who, back=False, may=False):
        answer = self.loop.create_future()

        def reply(yes):
            self.loop.call_soon_threadsafe(lambda: answer.done() or answer.set_result(yes))

        self.events.put(("ask", who, back, may, reply))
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
        self.live = []  # what brings this page up to date after a click, without building it again
        self.after(60, self.check)

    def check(self):
        """Show the scroll bar only while there is something to scroll to."""
        if not self.winfo_exists():
            return
        if not self.winfo_ismapped():
            return self.after(300, self.check)
        if self.top:  # after a click that redraws the page, stay where the person was
            self._parent_canvas.yview_moveto(self.top)
            self.top = 0.0
        needed = self._parent_canvas.yview() != (0.0, 1.0)
        if needed != self.shown:
            self.shown = needed
            self.configure(scrollbar_button_color=self.look.line if needed else self.look.back,
                           scrollbar_button_hover_color=self.look.soft if needed else self.look.back)
        return self.after(300, self.check)

    def spot(self):
        return self._parent_canvas.yview()[0]


class Window(ctk.CTk):
    MENU = (("", ("Dashboard", "Devices")), ("Customize", ("Buttons", "Drawing", "Appearance")), ("Support", ("Help",)))

    def __init__(self, engine):
        super().__init__()
        self.engine, self.settings = engine, Settings()
        self.state_now, self.note, self.where, self.saving = ("starting",), "", "Dashboard", None
        self.outer = self.page = self.worn = None  # worn: the brightness and theme the window was built with
        self.set_now, self.picked = "Drawing", None  # on the Buttons page: which set, and which button in it
        self.own_round = 0
        self.own = None  # the keys of a button being made, None while none is
        self.trouble = ""  # on the Devices page: what went wrong
        self.newer = ()  # a version that is out and newer than this one
        engine.buttons(self.settings["buttons"])
        self.dress_ipad()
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
        self.after(3000, self.check_news)
        self.clicked = 0.0
        self.bind_all("<Button-1>", self.touched, add="+")
        self.after(1200, self.prepare)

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

    @functools.lru_cache(maxsize=200)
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
        """Bring the window up to date. What is there stays, and only the parts that changed are drawn, because
        building widgets is slow on Windows."""
        worn = self.settings["look"], self.settings["color"]
        if worn != self.worn and self.outer and self.where == "Appearance":
            self.repaint(worn)
        elif worn != self.worn:
            self.build(worn)
        else:
            self.show()

    def repaint(self, worn):
        """Another theme for the menu and the Appearance page. The other pages are built again when they are opened."""
        c, page = Look(*worn), self.page
        if worn[0] != self.worn[0]:
            ctk.set_appearance_mode(worn[0].lower())
        self.look, self.worn, page.look = c, worn, c
        for name, (_, old) in list(self.pages.items()):
            if old is not page:
                del self.pages[name]
                old.destroy()
        self.configure(fg_color=c.back)
        page.configure(fg_color=c.back)
        bar = c.line if page.shown else c.back
        page.configure(scrollbar_button_color=bar, scrollbar_button_hover_color=c.soft if page.shown else c.back)
        parts = [self.outer]
        while parts:
            part = parts.pop()
            parts += part.winfo_children()
            if isinstance(part, CTkBaseClass):
                tones = {name: getattr(part, "_" + name, None) for name in PAINTED}
                put(part, **{name: getattr(c, tone.role) for name, tone in tones.items()
                             if isinstance(tone, Tone) and tone != getattr(c, tone.role)})
        self.show()

    def build(self, worn):
        old, spot, c = self.outer, self.page.spot() if self.page else 0.0, Look(*worn)
        self.look, self.worn, self.page, self.pages = c, worn, None, {}
        ctk.set_appearance_mode(worn[0].lower())
        self.configure(fg_color=c.back)
        self.outer = ctk.CTkFrame(self, fg_color=c.back, corner_radius=0)
        self.outer.place(x=0, y=0, relwidth=1, relheight=1)
        if old:
            self.outer.lower()  # behind the old one until it is finished, so there is no empty moment
        self.draw_top(c)
        side = ctk.CTkFrame(self.outer, fg_color=c.side, corner_radius=0, width=210)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self.menu = {}
        for group, pages in self.MENU:
            if group:
                self.text(side, group, 13, True, c.soft).pack(anchor="w", padx=27, pady=(12, 2))
            for page in pages:
                self.menu_item(side, page)
        self.safe_words = self.text(side, "", 13, color=c.soft)
        self.safe_words.pack(side="bottom", anchor="w", padx=27, pady=18)
        self.cat = ctk.CTkLabel(side, text="", image=self.art("cat", 92, THEMES["Cat"][0]))
        self.show(spot)
        if old:
            self.update_idletasks()
            self.outer.lift()
            self.after(300, old.destroy)  # not at once, because the button just clicked is in it

    def touched(self, _):
        self.clicked = time.monotonic()

    def prepare(self):
        """Build the pages nobody has opened yet, one at a time and never right after a click, so they open at once."""
        self.after(500, self.prepare)
        missing = [page for page in self.menu
                   if page != self.where and (page not in self.pages or self.pages[page][0] != self.about(page))]
        if not missing or time.monotonic() - self.clicked < 1.5 or self.state_now[0] in ("starting", "ask"):
            return
        page, self.page = self.page, None
        self.make(missing[0], 0.0)
        self.page = page

    def make(self, name, spot):
        """Build a page. The one it replaces goes a bit later, because the button just clicked may be in it."""
        if name in self.pages:
            self.after(300, self.pages[name][1].destroy)
        self.page = Page(self.outer, self.look, spot)
        self.pages[name] = self.about(name), self.page
        getattr(self, "show_" + name.lower())()

    def easy(self):
        """Is there a device that needs no code right now?"""
        return bool(self.engine.app and self.engine.app.place is not None and self.engine.memory.devices)

    def about(self, page):
        """What a page was built for. While this stays the same, the page is kept."""
        if page == "Dashboard":
            return self.state_now, self.note, self.has_news() and self.newer, self.safety(), self.easy()
        if page == "Devices":
            a = self.engine.app
            return (self.trouble, a and a.place, a and a.live and a.device and a.device["id"], time.localtime()[:3],
                    [(d["id"], d["seen"], d["ask"]) for d in self.engine.memory.devices])
        return (0 if self.own is None else self.own_round) if page == "Buttons" else None

    def show(self, spot=0.0):
        self.show_top()
        put(self.safe_words, text="{}.\n{}.".format(*self.safety()))
        for page in self.menu:
            self.paint_item(page, page == self.where)
        old, (about, kept) = self.page, self.pages.get(self.where, (None, None))
        if not kept or about != self.about(self.where):
            self.make(self.where, old.spot() if kept and kept is old else spot)
        else:
            self.page = kept
        for bring in self.page.live:
            bring()
        if self.page is not old:
            if old:
                old.pack_forget()
            self.page.pack(side="left", fill="both", expand=True, padx=(18, 2), pady=(18, 8))

    def live(self, bring):
        """Do this now, and again after every click while the page is shown."""
        self.page.live.append(bring)

    def draw_top(self, c):
        top = ctk.CTkFrame(self.outer, fg_color=c.side, corner_radius=0, height=58)
        top.pack(fill="x")
        top.pack_propagate(False)
        ctk.CTkLabel(top, text="", image=self.art("logo", 32)).pack(side="left", padx=(18, 10))
        self.text(top, "LaPad", 19, True).pack(side="left")
        pill = self.card(top, fg_color=c.quiet, corner_radius=16)
        pill.pack(side="left", padx=14)
        self.dot = ctk.CTkLabel(pill, text="", height=24)
        self.dot.pack(side="left", padx=(12, 6), pady=3)
        self.status = self.text(pill, "", 14, True, height=24)
        self.status.pack(side="left", padx=(0, 14), pady=3)
        self.leave_top = self.button(top, "Disconnect", self.stop_ipad, height=34, width=120)

    def show_top(self):
        c, kind = self.look, self.state_now[0]
        put(self.status, text={"starting": "Starting", "waiting": "Ready", "ask": "Waiting for you", "connected": "Connected",
                               "locked": "Stopped"}.get(kind, "Not running"))
        tint = c.strong if kind in ("waiting", "ask", "connected") else c.soft
        cat = self.worn[1] == "Cat"
        put(self.dot, image=self.art("paw", 16, tint) if cat else self.spot(tint))
        if cat != bool(self.cat.winfo_manager()):  # last in the menu, so it is the first to go when there is no room
            self.cat.pack(side="bottom", anchor="w", padx=24) if cat else self.cat.pack_forget()
        wanted = kind == "connected" and self.where != "Dashboard"
        if wanted != bool(self.leave_top.winfo_manager()):
            self.leave_top.pack(side="right", padx=18) if wanted else self.leave_top.pack_forget()

    def menu_item(self, side, page):
        c = self.look
        row = ctk.CTkFrame(side, fg_color="transparent", height=44)
        row.pack(fill="x", padx=(8, 12), pady=1)
        stripe = ctk.CTkFrame(row, width=3, height=22, corner_radius=1, fg_color=c.side)
        stripe.pack(side="left", padx=(0, 4))
        item = ctk.CTkButton(row, text="  " + page, anchor="w", height=42, corner_radius=10, font=(FONT, 15, "bold"),
                             hover_color=c.here, command=lambda: self.go(page))
        item.pack(side="left", fill="x", expand=True)
        self.menu[page] = stripe, item

    def paint_item(self, page, here):
        c, (stripe, item) = self.look, self.menu[page]
        put(stripe, fg_color=c.strong if here else c.side)
        put(item, image=self.art("ipad" if page == "Devices" else page.lower(), 20, c.strong if here else c.soft), text_color=c.text if here else c.soft,
            fg_color=c.here if here else "transparent")

    def go(self, page):
        self.where, self.own, self.picked, self.trouble = page, None, None, ""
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
        if kind in ("waiting", "connected") and self.has_news():
            self.news_card()
        getattr(self, "now_" + kind)(*rest)
        if kind in ("waiting", "connected"):
            self.status_cards(kind == "connected")
            self.switches(kind == "waiting" and rest[-1] != "Tailscale")

    def has_news(self):
        return bool(self.newer) and self.settings["news"] == "On" and self.settings["skip"] != self.spoken()

    def spoken(self):
        return ".".join(map(str, self.newer))

    def news_card(self):
        c = self.look
        card = self.card(self.page, fg_color=c.picked, border_color=c.main)
        card.pack(fill="x", pady=(0, 12))
        self.badge(card, "new", True).pack(side="left", padx=(16, 12), pady=12)
        self.button(card, "Get it", self.get_news, height=38, width=90).pack(side="right", padx=(8, 16))
        self.button(card, "Skip", self.skip_news, False, height=38, width=70).pack(side="right")
        words = ctk.CTkFrame(card, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True, pady=10)
        self.flow(words, f"LaPad {self.spoken()} is out", 15, True)
        self.flow(words, f"You have {lapad.VERSION}. Get it opens the download page on GitHub.", 13, color=c.soft)

    def get_news(self):
        webbrowser.open(RELEASES)

    def skip_news(self):
        """Don't show this version again. The next one will be."""
        self.settings["skip"] = self.spoken()
        self.save()
        self.draw()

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
        self.flow(words, "Connect your iPad or phone", 24, True)
        self.flow(words, "Point its camera at the code." if safe == "LaPad" else
                  "Point its camera at the code, or type this in its browser.", 14, color=c.soft, pady=(2, 10))
        row = ctk.CTkFrame(words, fg_color="transparent")
        row.pack(fill="x")
        # with LaPad's own encryption the address alone is not enough, because the iPad has to know the certificate
        for title, value, size, color in ((("If LaPad is still open there, type", f"{code[:3]} {code[3:]}", 34, c.strong),)
                                          if safe == "LaPad" else
                                          (("Address", url.removeprefix("http://"), 19, c.text),
                                           ("Code", f"{code[:3]} {code[3:]}", 34, c.strong))):
            part = ctk.CTkFrame(row, fg_color="transparent")
            part.pack(side="left", anchor="n", padx=(0, 30))
            self.text(part, title, 13, color=c.soft, height=20).pack(anchor="w")
            self.text(part, value, size, True, color, height=42).pack(anchor="w")
        if self.easy():
            self.flow(words, "A remembered device doesn't need the code. Just open LaPad on it.", 14, color=c.soft, pady=(8, 0))
        if self.note:
            self.flow(words, self.note, 14, True, c.strong, pady=(8, 0))

    def now_ask(self, who, back, may, reply, end):
        inside = self.message("Let this device back in?" if back else "Let this device in?",
                              f"A device at {who} {'was connected before' if back else 'has the right code'}. It will see and control this laptop.")
        self.flow(inside, "Only allow it if you are connecting right now.", 15, True, pady=(0, 16))
        yes = self.button(inside, "Allow", lambda: self.answer(reply, True), height=54)
        yes.pack(fill="x", pady=(0, 10))
        if may:
            keep = self.button(inside, "Allow and remember this device", lambda: self.answer(reply, "remember"), False, height=54)
            keep.pack(fill="x")
            self.flow(inside, "It then connects without a code, also on other days. Only for a device of your own.", 13,
                      color=self.look.soft, pady=(4, 10))
            keep.configure(state="disabled")
            self.after(700, lambda: keep.winfo_exists() and keep.configure(state="normal"))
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
        self.flow(words, "You're connected", 24, True)
        self.flow(words, "Your device can see and control this laptop. You can minimize this window, but closing it disconnects you.",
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
                  "Extra steady pen": ("Steady pen", "With pressure")}
        now = {"Picture": lambda: (self.settings["picture"], f"Up to {self.engine.options.width} wide"),
               "Pen": lambda: pencil[self.settings["pencil"]]}
        for i, (picture, title, value, more) in enumerate((
                ("ipad", "Device", "Connected" if connected else "Not connected", self.state_now[1] if connected else "Waiting for a scan"),
                ("lock", "Connection", *self.safety()),
                ("picture", "Picture", *now["Picture"]()),
                ("drawing", "Pen", *now["Pen"]()))):
            row.grid_columnconfigure(i, weight=1, uniform="card")
            card = self.card(row)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 5, 0 if i == 3 else 5))
            self.text(card, "  " + title, 13, True, c.soft, image=self.art(picture, 16, c.soft), compound="left",
                      height=20).pack(anchor="w", padx=14, pady=(12, 4))
            big = self.text(card, value, 17, True, c.strong if connected and i == 0 else c.text, height=24)
            big.pack(anchor="w", padx=14)
            small = self.text(card, more, 13, color=c.soft, height=20)
            small.pack(anchor="w", padx=14, pady=(0, 12))
            if title in now:
                self.live(lambda b=big, s=small, n=now[title]: (put(b, text=n()[0]), put(s, text=n()[1])))

    def switches(self, encryption):
        """Changing the encryption starts the server again, so that one is only offered while nobody is connected."""
        c, get = self.look, self.settings.get
        lock = (("lock", "Encryption", "Turn off only for older iPads and iPhones, or without internet",
                 lambda: get("connection") == "Encrypted", "connection", "Encrypted", "Not encrypted"),)
        grid = ctk.CTkFrame(self.box(self.page, "Quick switches"), fg_color="transparent")
        grid.pack(fill="x", padx=13, pady=(0, 13))
        for i, (picture, title, words, is_on, key, yes, no) in enumerate((
                ("drawing", "Pen pressure", "Press harder for thicker lines", lambda: get("pencil") != "Mouse", "pencil", "Pen with pressure", "Mouse"),
                ("steady", "Extra steady", "Smooths shaky lines", lambda: get("pencil") == "Extra steady pen", "pencil", "Extra steady pen", "Pen with pressure"),
                ("faster", "Faster picture", "Less sharp, less lag", lambda: get("picture") == "Faster", "picture", "Faster", "Sharp"),
                ("moon", "Dark window", "Easier on your eyes", lambda: get("look") == "Dark", "look", "Dark", "Light"),
                *(lock if encryption else ()))):
            grid.grid_columnconfigure(i % 2, weight=1, uniform="switch")
            on = is_on()
            tile = self.card(grid, fg_color=c.picked if on else c.quiet, border_color=c.main if on else c.line, corner_radius=12)
            tile.grid(row=i // 2, column=i % 2, sticky="nsew", padx=5, pady=5)
            badge = self.badge(tile, picture, on)
            badge.pack(side="left", padx=(12, 10), pady=11)
            switch = ctk.CTkSwitch(tile, text="", width=46, switch_width=44, switch_height=24, border_width=0, progress_color=c.main,
                                   fg_color=c.track, button_color=c.on_main if on else c.soft, button_hover_color=c.on_main,
                                   command=lambda k=key, y=yes, n=no, now=is_on: self.choose(k, n if now() else y))
            switch.pack(side="right", padx=(6, 12))
            words_side = ctk.CTkFrame(tile, fg_color="transparent")
            words_side.pack(side="left", fill="x", expand=True)
            self.text(words_side, title, 15, True, height=22).pack(anchor="w")
            self.flow(words_side, words, 13, color=c.soft)
            self.live(lambda now=is_on, t=tile, b=badge, p=picture, s=switch: self.paint_switch(now(), t, b, p, s))

    def paint_switch(self, on, tile, badge, picture, switch):
        c = self.look
        put(tile, fg_color=c.picked if on else c.quiet, border_color=c.main if on else c.line)
        put(badge, image=self.art(picture, 20, c.strong if on else c.soft), fg_color=mix(c.card, c.main, 0.38) if on else c.line)
        put(switch, button_color=c.on_main if on else c.soft)
        if bool(switch.get()) != on:
            switch.select() if on else switch.deselect()

    # the devices that need no code
    def show_devices(self):
        self.heading("Devices", "These connect without a code, whenever LaPad is open on this laptop.")
        devices = sorted(self.engine.memory.devices, key=lambda d: -d["seen"])
        if self.trouble:
            self.flow(self.page, self.trouble, 14, True, self.look.strong, pady=(0, 12))
        if self.engine.app and self.engine.app.place is None:
            self.message("Not while it isn't encrypted", "Someone on the Wi-Fi could copy what a remembered device uses to get in. "
                         "Turn on Encryption on the Dashboard, or use Tailscale.")
        elif not devices:
            self.message("No remembered devices", "Scan the code with your device, then click Allow and remember this device.")
        here = self.engine.app and self.engine.app.live and self.engine.app.device
        for device in devices:
            card = self.top_card()
            self.badge(card, "ipad", device is here).pack(side="left", padx=(16, 12), pady=12)
            self.button(card, "Forget", lambda d=device: self.forget(d["id"]), False, height=38, width=90).pack(side="right", padx=(8, 16))
            words = ctk.CTkFrame(card, fg_color="transparent")
            words.pack(side="left", fill="x", expand=True, pady=10)
            self.flow(words, device["kind"] + (" with Tailscale" if device["place"] else ""), 15, True)
            self.flow(words, f"Remembered {self.day(device['added'])}. " + ("Connected now." if device is here else
                      f"Last here {self.day(device['seen'])}.") + (" Asks you first next time." if device["ask"] else ""),
                      13, color=self.look.soft)
        if len(devices) > 1:
            self.button(self.page, "Forget all", lambda: self.forget(None), False, height=40, width=120).pack(anchor="w", pady=(0, 12))
        if devices:
            self.flow(self.page, f"Lost a device, or gave it away? Forget it here. LaPad also forgets a device that wasn't here for "
                      f"{memory.DAYS} days. Clicking Disconnect makes LaPad ask you before that device can come back.", 13, color=self.look.soft)

    @staticmethod
    def day(stamp):
        then = time.localtime(stamp)
        return "today" if then[:3] == time.localtime()[:3] else f"{then.tm_mday} {time.strftime('%B', then)}"

    def forget(self, name):
        self.trouble = ""
        self.engine.do(self.engine.forget(name))

    # the other pages
    def choices(self, title, key, words=""):
        card = self.box(self.page, title)
        if words:
            self.flow(card, words, 13, color=self.look.soft, padx=18, pady=(0, 8))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=13, pady=(0, 14))
        for name in Settings.CHOICES[key]:
            button = self.button(row, name, lambda n=name: self.choose(key, n), name == self.settings[key], height=42)
            button.pack(side="left", expand=True, fill="x", padx=5)
            self.live(lambda b=button, n=name: self.paint(b, n == self.settings[key]))

    def paint(self, button, main):
        c = self.look
        fill, words, over = (c.main, c.on_main, c.main_hover) if main else (c.quiet, c.text, c.quiet_hover)
        put(button, fg_color=fill, text_color=words, hover_color=over)

    def show_drawing(self):
        self.heading("Drawing", "How your Pencil or pen and the picture work.")
        self.choices("Your Pencil or pen works as a", "pencil")
        self.choices("Picture on your device", "picture")
        self.choices("The hand you draw with", "hand", "Left moves the buttons on an iPad or tablet to the other side, so your hand doesn't cover them.")

    def show_appearance(self):
        self.heading("Appearance", "The theme is for this window and your device.")
        self.themes()
        self.choices("Brightness of this window", "look")
        self.choices("Tell me when a new LaPad is out", "news", "LaPad asks GitHub when it opens and twice a day. It never downloads anything by itself.")

    def themes(self):
        grid = ctk.CTkFrame(self.box(self.page, "Theme"), fg_color="transparent")
        grid.pack(fill="x", padx=13, pady=(0, 13))
        for i, name in enumerate(THEMES):
            grid.grid_columnconfigure(i % 4, weight=1, uniform="theme")
            tile = ctk.CTkButton(grid, text=name, compound="top", height=74, corner_radius=12, font=(FONT, 15, "bold"),
                                 border_width=2, command=lambda n=name: self.choose("color", n))
            tile.grid(row=i // 4, column=i % 4, sticky="ew", padx=5, pady=5)
            self.live(lambda t=tile, n=name: self.paint_theme(t, n))

    def paint_theme(self, tile, name):
        c, here = self.look_of(self.worn[0], name), name == self.settings["color"]
        put(tile, image=self.dots(name, c.main, c.strong, c.quiet), fg_color=str(c.side), hover_color=str(c.here),
            text_color=str(c.text), border_color=self.look.strong if here else self.look.line)

    look_of = staticmethod(functools.lru_cache(maxsize=None)(Look))

    @functools.lru_cache(maxsize=50)
    def spot(self, color):
        image = Image.new("RGBA", (64, 64))
        ImageDraw.Draw(image).ellipse((0, 0, 63, 63), fill=color)
        return ctk.CTkImage(image, size=(8, 8))

    @functools.lru_cache(maxsize=50)
    def dots(self, name, *colors):
        """The colors of a theme next to each other, and a paw for the cat."""
        image = Image.new("RGBA", ((4 if name == "Cat" else 3) * 108 - 20, 88))
        for i, color in enumerate(colors):
            ImageDraw.Draw(image).ellipse((i * 108, 0, i * 108 + 87, 87), fill=color)
        if name == "Cat":
            paw = Image.open(HERE / "art" / "paw.png").convert("RGBA").resize((88, 88))
            image.paste(colors[1], (324, 0), paw.getchannel("A"))
        return ctk.CTkImage(image, size=(image.width // 4, 22))

    def dress_ipad(self):
        self.engine.wear(Look.for_ipad(self.settings["color"], self.settings["hand"]))

    def save(self):
        """In a moment, so that a click doesn't wait for the disk."""
        if self.saving:
            self.after_cancel(self.saving)
        self.saving = self.after(400, self.save_now)

    def save_now(self):
        self.saving = None
        self.settings.save()

    def choose(self, key, name):
        if self.settings[key] == name:
            return
        self.settings[key] = name
        self.save()
        if key in ("picture", "pencil", "connection"):
            getattr(self.engine, key)(name)
        if key in ("color", "hand"):
            self.dress_ipad()
        if key == "news":
            self.newer = ()
            self.check_news(again=False)
        if key == "look" and self.where != "Appearance":
            self.focus_set()  # the switch that was clicked is about to go away
        self.draw()

    # the Buttons page
    def show_buttons(self):
        page, row = self.page, ctk.CTkFrame(self.page, fg_color="transparent")
        self.heading("Buttons", "What your iPad or phone shows. Each set has its own buttons.")
        row.pack(fill="x", pady=(0, 12))
        for name in lapad.SETS:
            button = self.button(row, name, lambda n=name: self.pick_set(n), name == self.set_now, height=40)
            button.pack(side="left", expand=True, fill="x", padx=(0, 10) if name == "Drawing" else 0)
            self.live(lambda b=button, n=name: self.paint(b, n == self.set_now))
        title, grid = self.chips(lambda: f"Your {self.set_now.lower()} buttons ({len(self.chosen())} of {lapad.MAX_BUTTONS})")
        self.live(lambda: self.fill(title, grid, [(name, i == self.picked, functools.partial(self.pick, i))
                                                  for i, (name, _) in enumerate(self.chosen())]))
        if self.own is not None:
            return self.show_own()
        row = ctk.CTkFrame(page, fg_color="transparent")
        row.pack(fill="x", pady=(0, 12))
        hint = self.text(row, "", 14, height=36)
        hint.pack(side="left")
        over = self.button(row, "Start over", self.start_over, False, width=110, height=36)
        tools = [self.button(row, words, action, False, width=wide, height=36) for words, action, wide in (
            ("Remove", self.remove, 90), ("\u2192", lambda: self.shift(1), 46), ("\u2190", lambda: self.shift(-1), 46))]

        def bring():
            here = self.picked is not None
            name, keys = self.chosen()[self.picked] if here else ("", "")
            put(hint, text=f"{name}  presses  {self.spell(keys)}" if here else "Click a button to move or remove it.",
                text_color=self.look.text if here else self.look.soft, font=(FONT, 14, "bold" if here else "normal"))
            if here == bool(tools[0].winfo_manager()) and here != bool(over.winfo_manager()):
                return
            for tool in (over, *tools):
                tool.pack_forget()
            for tool in tools if here else (over,):
                tool.pack(side="right", padx=(8, 0))

        self.live(bring)
        full = lambda: len(self.chosen()) >= lapad.MAX_BUTTONS
        title2, grid2 = self.chips(lambda: "This set is full. Remove a button to add another" if full() else "Click to add")

        def ready():
            used = {keys for _, keys in self.chosen()}
            return [] if full() else [("Make my own", True, self.begin_own)] + [
                (name, False, functools.partial(self.add, name, keys)) for name, keys, *_ in lapad.READY if keys not in used]

        self.live(lambda: self.fill(title2, grid2, ready()))

    def chosen(self):
        return self.settings["buttons"][self.set_now]

    def chips(self, words, across=7):
        """A card for small buttons. fill() puts them in, and uses the same ones again every time."""
        card = self.card(self.page)
        card.pack(fill="x", pady=(0, 12))
        title = self.text(card, words(), 15, True)
        title.pack(anchor="w", padx=18, pady=(12, 6))
        title.words = words
        grid = ctk.CTkFrame(card, fg_color="transparent", height=1)
        grid.pack(fill="x", padx=12, pady=(0, 12))
        for i in range(across):
            grid.columnconfigure(i, weight=1, uniform="chips")
        grid.across, grid.made, grid.spots = across, [], []
        return title, grid

    def fill(self, title, grid, items):
        put(title, text=title.words())
        column, spots = 0, []
        for i, (name, here, action) in enumerate(items):
            if i == len(grid.made):
                chip = self.button(grid, "", None, height=38, width=10)
                chip.configure(font=(FONT, 13, "bold"))
                grid.made.append(chip)
            chip, wide = grid.made[i], 2 if len(name) > lapad.MAX_NAME else 1
            put(chip, text=name, command=action)
            self.paint(chip, here)
            spots.append((column // grid.across, column % grid.across, wide))
            if grid.spots[i:i + 1] != spots[-1:]:
                chip.grid(row=spots[-1][0], column=spots[-1][1], columnspan=wide, sticky="ew", padx=3, pady=3)
            column += wide
        for chip in grid.made[len(items):len(grid.spots)]:
            chip.grid_remove()
        if bool(spots) != bool(grid.winfo_manager()):  # an empty grid would keep its old height
            grid.pack(fill="x", padx=12, pady=(0, 12)) if spots else grid.pack_forget()
        grid.spots = spots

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
        self.save()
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
        self.own_round += 1  # asked for again, so it starts empty again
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
        self.heading("Help", f"You have LaPad {lapad.VERSION}.")
        for picture, title, words in (
                ("wifi", "It can't connect", "Put both on the same Wi-Fi, and check that your device has internet. An iPad or iPhone needs version 26.4 or newer. "
                 "On Android, tap Allow if the browser asks to reach devices on your network. "
                 "If not, turn off Encryption on the Dashboard. If Windows asks about the firewall, allow Private networks."),
                ("drawing", "Lines don't get thicker when I press", "Turn on Pen pressure, and use a brush that supports it. For games, turn it off."),
                ("faster", "It feels slow", "Turn on Faster picture, and stay close to your Wi-Fi router."),
                ("hand", "My hand clicks things", "Turn on the button with the pencil in the bar. It's called Pen only on phones."),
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

    def on_ask(self, who, back, may, reply):
        self.become("ask", who, back, may, reply, time.monotonic() + lapad.ASK_SECONDS)
        self.deiconify()
        self.attributes("-topmost", True)
        self.lift()
        self.bell()

    def on_silent(self):
        """A remembered device came in without a click here, so make sure that the person at the laptop notices."""
        self.deiconify()
        self.lift()
        self.bell()

    def on_devices(self):
        if self.where == "Devices":
            self.draw()

    def on_unsaved(self):
        self.trouble = "LaPad couldn't save this. The device may be remembered again after you close LaPad, so try again."

    def on_news(self, version):
        self.newer = version
        if self.state_now[0] in ("waiting", "connected") and self.where == "Dashboard":
            self.draw()

    def on_note(self, words):
        self.note = words
        if self.state_now[0] == "waiting" and self.where == "Dashboard":
            self.draw()

    # the clockwork
    def listen(self):
        try:
            while True:
                kind, *rest = self.engine.events.get_nowait()
                if kind in ("ask", "note", "news", "silent", "devices", "unsaved"):
                    getattr(self, "on_" + kind)(*rest)
                else:
                    self.become(kind, *rest)
        except queue.Empty:
            pass
        finally:  # also after a mistake in one of them, or the window would never hear anything again
            self.after(50, self.listen)

    def check_wifi(self):
        self.engine.do(self.engine.moved())
        self.after(5000, self.check_wifi)

    def check_news(self, again=True):
        if self.settings["news"] == "On":
            self.engine.do(self.engine.news())
        if again:
            self.after(NEWS_HOURS * 3600 * 1000, self.check_news)

    def leave(self):
        self.withdraw()
        if self.saving:
            self.settings.save()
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
