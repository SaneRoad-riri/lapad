"""The LaPad app for Windows: a window with the code, an Allow button, the status and the choices.

Run:  python window.py     (it takes the same options as lapad.py)
window.html draws the window and moves things in it. This file decides what it shows. Three threads work together:
the window itself on the main one, the server on another, and Window.run on a third, which takes everything that
happens in the window and in the server out of one queue, one thing at a time.
"""
import asyncio, base64, collections, heapq, json, os, queue, re, secrets, sys, threading, time, webbrowser
from pathlib import Path

import lapad  # first, because it tells Windows to use real pixels
import activity
import memory
import sound
import stream
import update
import qrcode

HERE = Path(__file__).parent
PICTURE = {"Sharp": (1600, 70), "Faster": (1280, 55)}  # width and quality
CONNECTION = {"Encrypted": False, "Not encrypted": True}
PENCIL = {"Mouse": 0, "Pen with pressure": 1, "Extra steady pen": 2}
# the main color, and for some a color for the backgrounds with how much of it they get, and one for highlights
THEMES = {"Wine": ("#a8344f", None, 0, None), "Rose": ("#a9506b", None, 0, None), "Purple": ("#8a68bd", "#6b45a8", 1.0, None),
          "Blue": ("#4a78ab", "#2f5f98", 0.9, None), "Matcha": ("#84a05f", "#4f8a3c", 1.25, None), "Gray": ("#75676d", None, 0, None),
          "Pastel": ("#e0a9c0", "#8474c4", 1.0, "#bfb2ea"), "Cat": ("#d08a4e", "#a8703c", 0.8, "#efbe8c")}
NEWS_HOURS = 12
SAVED = Path(os.environ.get("APPDATA", Path.home())) / "LaPad" / "settings.json"
DEVICES = SAVED.with_name("devices.dat")
HISTORY = SAVED.with_name("activity.dat")
UPDATED = SAVED.with_name("update.json")
MUTED = SAVED.with_name("muted.txt")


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
        self.lit = mix(self.card, main, 0.38)  # behind a small picture that is on

    @staticmethod
    def for_ipad(color, hand):
        """What the iPad page wears. It stays dark there, so that the picture of the laptop stands out."""
        c, paint = Look("Dark", color), {}
        if color != "Wine":  # that one is built into the page
            paint = {"back": c.back, "side": c.side, "card": c.quiet, "here": mix(c.side, c.main, 0.45), "main": c.main, "on": c.on_main,
                     "text": c.text, "soft": c.soft, "strong": c.strong, "field": mix(c.back, "#000000", 0.35), "edge": mix(c.quiet, c.main, 0.35)}
        return {"hand": hand, "cat": color == "Cat", "paint": paint}


class Settings(dict):
    """The choices on the Settings page, kept for next time."""
    CHOICES = {"look": ("Dark", "Light"), "color": tuple(THEMES), "picture": tuple(PICTURE),
               "hand": ("Right", "Left"), "news": ("On", "Off"), "sound": ("On", "Off"), "alone": ("Off", "On"),
               "pencil": tuple(PENCIL), "connection": tuple(CONNECTION),
               "stream": ("Off", "On"), "stream_from": stream.SOURCES, "stream_cover": tuple(stream.COVERS)}

    def __init__(self):
        super().__init__({k: v[0] for k, v in self.CHOICES.items()}, skip="", stream_key="")
        self["welcomed"] = SAVED.exists()  # who used LaPad before doesn't need the welcome
        try:
            old = json.loads(SAVED.read_text())
            self.update({k: old[k] for k, v in self.CHOICES.items() if old.get(k) in v})
            self["buttons"], self["skip"] = old.get("buttons"), str(old.get("skip", ""))
            self["stream_key"] = str(old.get("stream_key", ""))
            self["welcomed"] = old.get("welcomed", True) is not False
        except (OSError, ValueError, AttributeError):
            pass
        self["buttons"] = lapad.tidy_buttons(self.get("buttons"))
        if not re.fullmatch(r"[\w-]{32}", self["stream_key"], re.ASCII):  # kept, so that the link in OBS works next time too
            self["stream_key"] = secrets.token_urlsafe(24)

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
        self.audible, self.alone = True, False  # may the device play the laptop's sound, and is the laptop muted meanwhile
        sound.note = MUTED
        sound.restore()
        self.sets, self.look, self.memory = lapad.tidy_buttons(), {}, memory.Memory(DEVICES)
        self.stream = stream.Stream(options.port + 1, lambda state: self.events.put(("stream", state)))
        self.activity = activity.Activity(HISTORY)
        self.loop = asyncio.new_event_loop()
        self.updates = update.Updater(lambda state: self.events.put(("update", state)), lambda: bool(self.app and self.app.busy), UPDATED)
        self.updates.look_back()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.do(self.updates.tidy())
        self.do(self.tick())

    def do(self, job):
        return asyncio.run_coroutine_threadsafe(job, self.loop)

    async def tick(self):
        """Once a second, for the Activity page."""
        while True:
            await asyncio.sleep(1)
            self.activity.tick()
            self.events.put(("tick",))

    async def start(self):
        await self.stop()
        try:
            self.app, self.ip = lapad.build(self.options, self, self.memory)
            self.app.buttons, self.app.look, self.app.sound = self.sets, self.look, self.audible
            self.app.alone = self.alone
            self.app.stream, self.stream.app = self.stream, self.app
            self.app.activity = self.activity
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
        self.activity.finish()
        await asyncio.to_thread(sound.finish)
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

    def hear(self, name):
        """May the device play the laptop's sound? On or Off, now and next time."""
        self.audible = name == "On"
        if self.app:
            self.do(self.app.hear(self.audible))

    def only(self, name):
        """Play the sound only on the device? On or Off, now and next time."""
        self.alone = name == "On"
        if self.app:
            self.loop.call_soon_threadsafe(self.app.only, self.alone)

    def livestream(self, settings):
        """Livestream mode as chosen in the window. Call it at the start and after every choice, also of a theme."""
        self.do(self.stream.set(settings["stream"] == "On", settings["stream_from"], settings["stream_cover"], settings["stream_key"],
                                Look.for_ipad(settings["color"], settings["hand"])["paint"]))

    def window_ready(self, handle):
        """Call it once the window is there, with its handle on Windows, so that livestream mode can hide it."""
        self.loop.call_soon_threadsafe(self.stream.attach, handle)

    def cover(self, on):
        """Cover the stream, or show it again."""
        self.do(self.stream.hide(on))

    async def news(self):
        """Ask GitHub if there is a newer LaPad. It only looks: nothing is downloaded, and nothing about you is sent."""
        await self.updates.check()

    def update(self):
        """The person clicked Update: download, check and install it. LaPad closes for that and opens again."""
        self.loop.call_soon_threadsafe(self.updates.start)

    def cancel_update(self):
        self.loop.call_soon_threadsafe(self.updates.cancel)

    def install_update(self):
        """The person clicked Restart now, for an update that waited because a device was connected."""
        self.do(self.updates.install())

    # what lapad.App calls, in place of the Terminal
    def waiting(self, app):
        self.events.put(("waiting", app.url, app.code, app.link, app.safe))

    def connected(self, who, silent=False):
        self.events.put(("connected", who))
        if silent:
            self.events.put(("silent",))

    def note(self, text):
        self.events.put(("note", text))

    def sound(self, state):
        self.events.put(("sound", state))  # see sound.Ear, and off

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


Late = collections.namedtuple("Late", "when count job")  # something to do later, soonest first


class Window:
    """Everything the window knows. It talks to window.html through a view: View on a laptop, a stand-in when testing."""

    def __init__(self, engine, view):
        self.engine, self.view, self.settings = engine, view, Settings()
        self.state_now, self.note, self.trouble = ("starting",), "", ""
        self.asked = 0  # how many times it asked about a device, so that an answer can't be for another one
        self.heard = 0  # how many things window.html said that are done
        self.newer = engine.updates.state  # about a newer LaPad: the words of every step are in window.html
        self.sound = "off"  # what the device does with the laptop's sound, see sound.Ear
        self.stream = {**engine.stream.state(), "on": self.settings["stream"] == "On"}  # livestream mode, see Stream.state
        self.up = self.saving = self.over = self.watching = False  # watching: is the Activity page open
        self.told = None  # which version of the history window.html has
        self.later, self.count = [], 0
        engine.buttons(self.settings["buttons"])
        self.dress_ipad()
        if self.settings["picture"] != "Sharp":  # Sharp also leaves --width and --quality as they were given
            engine.picture(self.settings["picture"])
        if self.settings["pencil"] != "Mouse":  # Mouse also leaves --pressure as it was given
            engine.pencil(self.settings["pencil"])
        engine.hear(self.settings["sound"])
        engine.only(self.settings["alone"])
        if self.settings["connection"] != "Encrypted":  # Encrypted also leaves --plain as it was given
            engine.options.plain = True
        engine.livestream(self.settings)

    # what window.html is made of, before anything happened
    def page(self):
        """window.html with the pictures, the colors and the lists in it, so that it opens without loading anything."""
        art = {f.stem: "data:image/png;base64," + base64.b64encode(f.read_bytes()).decode()
               for f in (HERE / "art").glob("*.png") if f.stem != "logo"}
        boot = {"art": art, "looks": {mode: {name: vars(Look(mode, name)) for name in THEMES} for mode in Settings.CHOICES["look"]},
                "choices": {k: v for k, v in Settings.CHOICES.items()}, "ready": [r[:2] for r in lapad.READY],
                "sets": lapad.tidy_buttons(), "most": lapad.MAX_BUTTONS, "name": lapad.MAX_NAME, "keys": list(lapad.KEY),
                "hold": list(lapad.HOLD), "version": lapad.VERSION, "days": memory.DAYS, "state": self.state()}
        return (HERE / "window.html").read_text(encoding="utf-8").replace("/*BOOT*/null", json.dumps(boot).replace("<", "\\u003c"))

    def look(self):
        return Look(self.settings["look"], self.settings["color"])

    def safety(self):
        """What the window says about encryption: the short answer and the reason."""
        safe = self.engine.app.safe if self.engine.app else "LaPad"
        if safe:
            return "Encrypted", "With Tailscale" if safe == "Tailscale" else "Use home Wi-Fi"
        return "Not encrypted", "Home Wi-Fi only"

    def easy(self):
        """Is there a device that needs no code right now?"""
        return bool(self.engine.app and self.engine.app.place is not None and self.engine.memory.devices)

    def news(self):
        """The card about a newer LaPad, or None. An offer can be skipped or turned off. What was started is always shown."""
        step = self.newer["step"]
        if step == "none" or step in ("offer", "page") and (self.settings["news"] == "Off" or self.settings["skip"] == self.newer["version"]):
            return None
        return self.newer

    def state(self):
        """What window.html shows, as plain JSON."""
        kind, *rest = self.state_now
        now = {"kind": kind}
        if kind == "waiting":
            url, code, link, safe = rest
            now |= {"address": url.removeprefix("http://"), "code": code, "scan": self.scan(link), "safe": safe}
        elif kind == "ask":
            who, back, may, _, end = rest
            now |= {"who": who, "back": back, "may": may, "id": self.asked, "left": max(0, end - time.monotonic())}
        elif kind == "connected":
            now["who"] = rest[0]
        elif kind == "problem":
            now |= {"title": rest[0], "words": rest[1]}
        return {"now": now, "note": self.note, "safety": self.safety(), "easy": self.easy(), "wide": self.engine.options.width,
                "news": self.news(), "sound": self.sound, "stream": self.stream, "devices": self.devices(), "trouble": self.trouble,
                "open": bool(self.engine.app and self.engine.app.place is None), "heard": self.heard,
                "activity": self.engine.activity.state(self.engine.app.screen.packed if self.engine.app else (0, 0, 0)),
                "settings": {k: self.settings[k] for k in (*Settings.CHOICES, "buttons", "welcomed")}}

    @staticmethod
    def scan(link):
        """The code to scan, as its size and the lines to draw."""
        q = qrcode.QRCode(border=0)
        q.add_data(link)
        q.make(fit=True)
        rows = ["".join("#" if on else " " for on in row) for row in q.get_matrix()]
        return len(rows), "".join(f"M{run.start()} {y}h{len(run[0])}v1h-{len(run[0])}z" for y, row in enumerate(rows)
                                  for run in re.finditer("#+", row))

    def devices(self):
        a = self.engine.app
        here = a and a.live and a.device
        return [{"id": d["id"], "kind": d["kind"] + (" with Tailscale" if d["place"] else ""), "here": d is here,
                 "words": f"Remembered {self.day(d['added'])}. " + ("Connected now." if d is here else f"Last here {self.day(d['seen'])}.")
                 + (" Asks you first next time." if d["ask"] else "")}
                for d in sorted(self.engine.memory.devices, key=lambda d: -d["seen"])]

    @staticmethod
    def day(stamp):
        then = time.localtime(stamp)
        return "today" if then[:3] == time.localtime()[:3] else f"{then.tm_mday} {time.strftime('%B', then)}"

    # what window.html can ask for. The names here are the only ones it can use
    def do_hello(self):
        """The page is there, and it wants to know what to show."""
        self.up, self.told, self.watching = True, None, False

    def do_choose(self, key, name):
        if name not in Settings.CHOICES.get(key, ()) or self.settings[key] == name:
            return
        self.settings[key] = name
        self.save()
        if key in ("picture", "pencil", "connection", "sound", "alone"):
            getattr(self.engine, {"sound": "hear", "alone": "only"}.get(key, key))(name)
        if key in ("color", "hand"):
            self.dress_ipad()
        if key in ("color", "stream", "stream_from", "stream_cover"):
            self.engine.livestream(self.settings)
        if key in ("color", "look"):
            self.view.paint(self.look(), self.settings["look"] == "Dark")
        if key == "news":
            self.check_news(again=False)

    def do_buttons(self, sets):
        self.settings["buttons"] = lapad.tidy_buttons(sets)
        self.save()
        self.engine.buttons(self.settings["buttons"])

    def do_answer(self, number, yes):
        """An answer counts only for the device it was asked about."""
        if self.state_now[0] == "ask" and number == self.asked and yes in (True, False, "remember"):
            self.state_now[4](yes)
            self.view.on_top(False)

    def do_disconnect(self):
        self.engine.do(self.engine.disconnect())

    def do_unlock(self):
        self.engine.do(self.engine.unlock())

    def do_again(self):
        self.become("starting")
        self.engine.do(self.engine.start())

    def do_forget(self, name=None):
        self.trouble = ""
        self.engine.do(self.engine.forget(name))

    def do_page(self, name=""):
        """Another page was opened, so an old problem is over."""
        self.trouble = ""
        self.watching = name == "Activity"

    def do_clear_history(self):
        self.engine.activity.clear()

    def do_cover(self, on):
        self.engine.cover(on is True)

    def do_get_news(self):
        webbrowser.open(update.RELEASES)

    def do_update(self):
        self.engine.update()

    def do_cancel_update(self):
        self.engine.cancel_update()

    def do_install_update(self):
        self.engine.install_update()

    def do_skip_news(self, forever=True):
        """Put the card away. After Skip, this version isn't offered again. The next one will be."""
        if forever:
            self.settings["skip"] = self.newer.get("version", "")
            self.save()
        self.newer = {"step": "none"}

    def do_welcomed(self):
        self.settings["welcomed"] = True
        self.save()

    def do_leave(self):
        self.leave()

    # news from the engine
    def become(self, *state):
        self.state_now, self.note = state, ""
        if state[0] != "ask":
            self.view.on_top(False)

    def on_ask(self, who, back, may, reply):
        self.asked += 1
        self.become("ask", who, back, may, reply, time.monotonic() + lapad.ASK_SECONDS)
        self.view.front(True)

    def on_silent(self):
        """A remembered device came in without a click here, so make sure that the person at the laptop notices."""
        self.view.front(False)

    def on_devices(self):
        pass  # the list is in every state

    def on_unsaved(self):
        self.trouble = "LaPad couldn't save this. The device may be remembered again after you close LaPad, so try again."

    def on_update(self, state):
        self.newer = state
        if state.get("now_close"):  # the installer waits until this LaPad is gone
            self.leave()

    def on_stream(self, state):
        self.stream = state

    def on_sound(self, state):
        self.sound = state

    def on_tick(self):
        pass  # the numbers are in every state

    def on_note(self, words):
        self.note = words

    def on_page(self, number, name, args):
        """Something window.html said."""
        job = getattr(self, "do_" + str(name), None)
        self.heard = number
        if job:
            job(*args)

    # the clockwork
    def after(self, seconds, job):
        self.count += 1
        heapq.heappush(self.later, Late(time.monotonic() + seconds, self.count, job))

    def run(self):
        self.engine.do(self.engine.start())
        self.after(5, self.check_wifi)
        self.after(3, self.check_news)
        self.save()  # the first time, so that the link for OBS is the same from now on
        while not self.over:
            try:
                wait = max(0, self.later[0].when - time.monotonic())
                try:
                    kind, *rest = self.engine.events.get(timeout=wait)
                    if kind == "tick" and not self.watching:
                        continue  # nobody looks at the numbers, so leave the screen alone
                    if hasattr(self, "on_" + kind):
                        getattr(self, "on_" + kind)(*rest)
                    else:
                        self.become(kind, *rest)
                except queue.Empty:
                    heapq.heappop(self.later).job()
                    continue
                if self.up and not self.over and self.engine.events.empty():
                    state = self.state()
                    if state["activity"]["version"] == self.told:
                        del state["activity"]["past"]  # it can be long, and window.html still has it
                    self.told = state["activity"]["version"]
                    self.view.show(state)
            except Exception:  # after a mistake in one of them, the window must still hear the next one
                if sys.stderr:
                    sys.excepthook(*sys.exc_info())

    def check_wifi(self):
        self.after(5, self.check_wifi)
        self.engine.do(self.engine.moved())

    def check_news(self, again=True):
        if again:
            self.after(NEWS_HOURS * 3600, self.check_news)
        if self.settings["news"] == "On":
            self.engine.do(self.engine.news())

    def dress_ipad(self):
        self.engine.wear(Look.for_ipad(self.settings["color"], self.settings["hand"]))

    def save(self):
        """In a moment, so that a click doesn't wait for the disk."""
        if not self.saving:
            self.saving = True
            self.after(0.4, self.save_now)

    def save_now(self):
        if self.saving:
            self.saving = False
            self.settings.save()

    def leave(self):
        self.over = True
        self.view.hide()
        self.save_now()
        try:
            self.engine.do(self.engine.stop()).result(3)  # lets go of the mouse button too
        except Exception:
            pass
        self.view.close()


class Said:
    """The only thing window.html can call in Python. It puts what was said in the queue and answers at once."""

    def __init__(self, events):
        self._events = events

    def say(self, number, name, args):
        self._events.put(("page", int(number), str(name), list(args)))


class View:
    """The real window: Windows draws the frame, and Microsoft's WebView2 draws window.html inside it."""

    def __init__(self):
        self.window, self.leaving = None, False

    def open(self, window):
        import webview  # here, because only the real window needs it
        look, screen = window.look(), webview.screens[0]
        big = 1  # Windows makes everything bigger on most laptops. The screen is in real pixels, and the window isn't
        if sys.platform == "win32":
            import ctypes
            big = ctypes.windll.user32.GetDpiForSystem() / 96
        self.window = webview.create_window(
            "LaPad", html=window.page(), js_api=Said(window.engine.events), background_color=look.back, min_size=(880, 460),
            width=max(880, min(1016, int(screen.width / big) - 40)), height=max(460, min(816, int(screen.height / big) - 100)))
        self.window.events.closing += lambda: self.closing(window)
        self.window.events.shown += lambda: self.shown(window, look)
        threading.Thread(target=window.run, daemon=True).start()
        # its own folder and not a private one, because Windows opens it faster the next time
        webview.start(gui="edgechromium" if sys.platform == "win32" else None, private_mode=False, storage_path=str(self.folder()),
                      icon=str(HERE / "lapad.ico"))

    @staticmethod
    def folder():
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / ".cache")) / "LaPad" / "WebView2"

    def shown(self, window, look):
        """The window is there, and window.html isn't yet. So in livestream mode it is hidden before it shows a code."""
        window.engine.window_ready(self.handle())
        self.paint(look, window.settings["look"] == "Dark")

    def closing(self, window):
        """The first time, LaPad says goodbye to the iPad and then closes by itself. The second time, it closes at once."""
        if self.leaving:
            return True
        self.leaving = True
        window.engine.events.put(("page", window.heard, "leave", []))
        return False

    def show(self, state):
        self.window.run_js(f"show({json.dumps(state)})")

    def hide(self):
        self.window.hide()

    def close(self):
        self.leaving = True
        self.window.destroy()

    # the rest talks to Windows directly
    def handle(self):
        return self.window.native.Handle.ToInt64() if sys.platform == "win32" and self.window and self.window.native else None

    def paint(self, look, dark):
        """Give the title bar the color of the theme. Windows 10 only knows dark and light."""
        hwnd = self.handle()
        if hwnd:
            import ctypes
            color = lambda c: int(c[5:7] + c[3:5] + c[1:3], 16)
            for what, value in ((20, int(dark)), (35, color(look.side)), (36, color(look.soft))):
                value = ctypes.c_int(value)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), what, ctypes.byref(value), 4)

    def on_top(self, on):
        hwnd = self.handle()
        if hwnd:
            import ctypes
            ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1 if on else -2), 0, 0, 0, 0, 0x13)

    def front(self, stay):
        """Show the window over the others, with a sound. With stay, it stays there until on_top(False)."""
        hwnd = self.handle()
        if hwnd:
            import ctypes, winsound
            if ctypes.windll.user32.IsIconic(ctypes.c_void_p(hwnd)):
                ctypes.windll.user32.ShowWindow(ctypes.c_void_p(hwnd), 9)
            self.on_top(True)  # also brings it to the front when Windows doesn't let it take the keyboard
            ctypes.windll.user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
            if not stay:
                self.on_top(False)
            winsound.MessageBeep()


WEBVIEW = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
GET_WEBVIEW = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"  # Microsoft's small installer for it


def has_webview():
    """Is Microsoft's WebView2 here? It comes with Windows 11, and most Windows 10 laptops have it."""
    import winreg
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\"),
                       (winreg.HKEY_CURRENT_USER, "SOFTWARE\\")):
        try:
            with winreg.OpenKey(root, path + WEBVIEW) as key:
                if winreg.QueryValueEx(key, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def main():
    options = lapad.options()
    if sys.platform == "win32":  # its own taskbar button and icon
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LaPad")
        if not has_webview():
            if ctypes.windll.user32.MessageBoxW(None, "LaPad needs Microsoft Edge WebView2 to show its window, and this laptop "
                                                "doesn't have it.\n\nDownload it from Microsoft? Install it, then open LaPad again.",
                                                "LaPad", 0x44) == 6:
                webbrowser.open(GET_WEBVIEW)
            return
    view = View()
    view.open(Window(Engine(options), view))
    sound.finish()
    os._exit(0)  # everything is saved, and nothing may keep LaPad open now


if __name__ == "__main__":
    main()
