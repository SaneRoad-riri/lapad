"""How well the connected device keeps up, and when devices were connected. The Activity page in the window shows it.

It counts pictures, bytes and time, and nothing else: no addresses, and nothing of what is on the screen, drawn or typed.
The history stays on this laptop. On Windows the file is encrypted for this Windows account.
"""
import collections, json, math, os, statistics, threading, time

from memory import KINDS, locked

DAYS = 30           # how long the history is kept
MOST = 200          # connections in it
SECONDS = 60        # how much the live graphs show
POINTS = 40         # the graph of a past connection
GONE = 3.0          # a picture that takes longer than this was waiting for a device that is asleep or out of reach
WAIT = 120          # a device that is back within this many seconds carries on with the same connection
SHORT = 5           # a connection of fewer seconds isn't worth a line
JUMP = 20           # after a pause this long between two ticks, the laptop itself was asleep
NUMBERS = {"at": float, "min": float, "worst": int, "drops": int, "mb": float}


class Now:
    """The connection that is there, or was until a moment ago."""

    def __init__(self, kind, who, safe, at):
        self.kind, self.who, self.safe, self.at = kind, who, safe, at
        self.left = None  # when it went away, if it did
        self.drops, self.bytes = 0, 0
        self.every = []   # the delay in every second, None while it was away
        self.ms, self.fps, self.mbps = (collections.deque([None] * SECONDS, SECONDS) for _ in range(3))
        self.fresh()

    def fresh(self):
        self.pending, self.delays = collections.deque(), []  # when the pictures on their way were sent, and how long others took
        self.shown = self.sent = 0  # pictures and bytes in this second
        self.last = None

    def second(self, now):
        """Close one second. When nothing moved there were no pictures, so the delay stays what it was."""
        late = now - self.pending[0] if self.pending else 0
        if self.left is not None or late > GONE:
            self.delays, sample = [], (None, None, None)
        else:
            if self.delays:
                self.last = round(statistics.median(self.delays) * 1000)
            stuck = round(late * 1000)  # a picture that still isn't there counts too
            delay = max(self.last or 0, stuck) if self.last is not None or stuck > 100 else None
            sample = (delay, self.shown, round(self.sent * 8 / 1e6, 2))
        self.shown, self.sent, self.delays = 0, 0, []
        self.every.append(sample[0])
        for line, value in zip((self.ms, self.fps, self.mbps), sample):
            line.append(value)

    def sums(self):
        known = [d for d in self.every if d is not None]
        return (round(statistics.median(known)) if known else None), max(known, default=0)

    def line(self):
        """The whole connection as a few points."""
        every = list(self.every)
        while every and every[-1] is None:
            every.pop()
        many = min(POINTS, len(every))
        points = []
        for i in range(many):
            part = every[i * len(every) // many:(i + 1) * len(every) // many]
            known = [d for d in part if d is not None]
            points.append(round(statistics.median(known)) if len(known) * 2 >= len(part) else None)
        return points


class Activity:
    """The server tells it what happens, tick() is called once a second, and the window reads state()."""

    def __init__(self, path):
        self.path, self.lock = path, threading.RLock()
        self.now, self.past, self.ticked = None, [], time.time()
        self.version = 0   # goes up when the history changed
        self.trouble = ""
        try:
            for c in json.loads(locked(path.read_bytes(), True)):
                if not all(math.isfinite(c[k]) for k in NUMBERS):
                    raise ValueError
                line = [None if p is None else int(p) for p in c["line"]][:POINTS]
                self.past.append({k: kind(c[k]) for k, kind in NUMBERS.items()} | {
                    "kind": c["kind"] if c["kind"] in KINDS else "Device", "safe": str(c["safe"])[:40],
                    "mid": None if c["mid"] is None else int(c["mid"]), "line": line})
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            self.past = []  # there is no file yet, or it is damaged or from another laptop
        self.tidy()

    # what the server tells
    def came(self, kind, who, safe, same):
        """same: it is the device that was here before, so this isn't a new connection if it was only just gone."""
        with self.lock:
            n, now = self.now, time.time()
            if n and same and (n.left is None or now - n.left < WAIT):
                n.left, n.who, n.safe = None, who, safe or ""
                n.drops += 1
                n.fresh()
                return
            self.finish()
            self.now = Now(kind if kind in KINDS else "Device", who, safe or "", now)

    def sent(self, size):
        with self.lock:
            if self.now:
                self.now.sent += size
                self.now.bytes += size
                self.now.pending.append(time.perf_counter())

    def shown(self):
        with self.lock:
            n = self.now
            if n and n.pending:
                took = time.perf_counter() - n.pending.popleft()
                n.shown += 1
                if took <= GONE:
                    n.delays.append(took)

    def left(self, back):
        """back: it may still come back by itself."""
        with self.lock:
            if self.now and self.now.left is None:
                self.now.left = time.time()
                self.now.pending.clear()
            if not back:
                self.finish()

    def tick(self):
        with self.lock:
            now, before = time.time(), self.ticked
            self.ticked, n = now, self.now
            if not n:
                return
            if abs(now - before) > JUMP and n.left is None:  # the laptop slept, and that isn't time together
                n.left = before
                self.finish()
                self.now = Now(n.kind, n.who, n.safe, now)
            elif n.left is not None and now - n.left >= WAIT:
                self.finish()
            else:
                n.second(time.perf_counter())

    def finish(self):
        """Put the connection in the history."""
        with self.lock:
            n, self.now = self.now, None
            if not n:
                return
            seconds = (n.left or time.time()) - n.at
            if seconds < SHORT:
                return
            mid, worst = n.sums()
            self.past.insert(0, {"at": n.at, "min": round(seconds / 60, 3), "kind": n.kind, "safe": n.safe, "mid": mid, "worst": worst,
                                 "drops": n.drops, "mb": round(n.bytes / 1e6, 1), "line": n.line()})
            self.tidy()
            self.save()

    # the history
    def tidy(self):
        old = time.time() - DAYS * 86400
        self.past = sorted((c for c in self.past if c["at"] > old), key=lambda c: -c["at"])[:MOST]
        self.version += 1

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            new = self.path.with_suffix(".new")
            new.write_bytes(locked(json.dumps(self.past).encode()))
            os.replace(new, self.path)
        except OSError:
            pass  # it still shows until LaPad is closed

    def clear(self):
        """Forget every past connection. It says so if the file is still there, because then they would come back."""
        with self.lock:
            self.version += 1
            try:
                self.path.unlink(missing_ok=True)
                self.path.with_suffix(".new").unlink(missing_ok=True)
            except OSError:
                self.trouble = "LaPad couldn't delete the history. Try again in a moment."
                return
            self.past, self.trouble = [], ""

    def days(self):
        """Minutes together on each of the last 7 days, oldest first. One that went past midnight counts on both days."""
        t = time.localtime()
        edges = [time.mktime((t.tm_year, t.tm_mon, t.tm_mday + i, 0, 0, 0, 0, 0, -1)) for i in range(-6, 2)]
        spans = [(c["at"], c["at"] + c["min"] * 60) for c in self.past]
        if self.now:
            spans.append((self.now.at, self.now.left or time.time()))
        return [round(sum(max(0, min(b, end) - max(a, start)) for a, b in spans) / 60) for start, end in zip(edges, edges[1:])]

    def state(self, picture=(0, 0, 0)):
        """What the Activity page shows. picture: the width, height and quality of the newest one."""
        with self.lock:
            n, now = self.now, None
            if n:
                mid, worst = n.sums()
                now = {"kind": n.kind, "who": n.who, "safe": n.safe, "since": n.at * 1000, "ms": list(n.ms), "fps": list(n.fps),
                       "mbps": list(n.mbps), "mb": n.bytes / 1e6, "drops": n.drops, "mid": mid, "slowest": worst, "width": picture[0], "height": picture[1],
                       "quality": picture[2]}
            return {"now": now, "days": self.days(), "version": self.version, "trouble": self.trouble,
                    "past": [c | {"at": round(c["at"] * 1000)} for c in self.past]}
