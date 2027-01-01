"""What the laptop plays, for the device that is connected. Windows 10 (2004) and newer give the sound of all programs before
the laptop's volume and mute change it, so the laptop itself can be silent. If that doesn't work, LaPad takes the copy of
what goes to the speakers, which some laptops silence together with them. Nothing is recorded or kept, and the microphone
isn't used.

The sound isn't compressed. It needs 1.5 Mbit/s, little next to the picture, and compressing it would add delay.
"""
import asyncio, os, struct, sys, threading, time
from collections import deque

RATE = 48000          # frames a second; one frame is a left and a right sample of 2 bytes each
PIECE = 480           # frames sent at once, which is 10 ms
WAITING = 10          # pieces that may wait to be sent. When the Wi-Fi is slower than that, the oldest are left out
QUIET = 50            # silent pieces after which nothing is sent until there is sound again

DEAF = 4              # quarters of a second in which the laptop plays something but no sound arrives here

works = sys.platform == "win32"
note = None           # the file that says which speakers LaPad muted, so that a crash can't leave them muted
ears = []             # the threads that listen now
kept = []             # objects of ours that Windows may still use


def head(place):
    """In front of each piece: its place in the sound, counted in pieces, and four zeros. Pictures have their size there."""
    return struct.pack(">II", place & 0xFFFFFFFF, 0)


class Speakers:
    """The sound of the laptop's current speakers or headphones. Everything happens on the thread that made it."""

    def __init__(self, name=None, apart=True):
        """name: only these speakers, to give them their sound back. Without it, the ones in use, to listen.
        apart: take the sound before the laptop's volume and mute. If Windows can't, it is False afterwards, and why says it."""
        import ctypes
        from ctypes import wintypes as w
        self.c = ctypes
        self.ole, self.kernel = ctypes.WinDLL("ole32"), ctypes.WinDLL("kernel32")
        self.ole.CoCreateInstance.argtypes = (ctypes.c_void_p, ctypes.c_void_p, w.DWORD, ctypes.c_void_p, ctypes.c_void_p)
        self.ole.CoTaskMemFree.argtypes, self.ole.CoTaskMemFree.restype = (ctypes.c_void_p,), None
        self.kernel.CreateEventW.argtypes = (ctypes.c_void_p, w.BOOL, w.BOOL, ctypes.c_void_p)
        self.kernel.CreateEventW.restype = w.HANDLE
        self.kernel.WaitForSingleObject.argtypes = (w.HANDLE, w.DWORD)
        self.kernel.CloseHandle.argtypes = (w.HANDLE,)
        self.finder = self.device = self.client = self.capture = self.event = self.volume = self.meter = self.programs = None
        self.name, self.hushed, self.apart, self.why = "", False, apart, ""
        self.ready = self.ole.CoInitializeEx(None, 0) >= 0  # this thread has nothing to do with the window's
        try:
            self._open(name)
        except BaseException:
            self.close()
            raise

    def _id(self, text):
        out = (self.c.c_byte * 16)()
        self._ok(self.ole.CLSIDFromString(self.c.c_wchar_p(text), out))
        return out

    @staticmethod
    def _ok(result):
        if result < 0:
            raise OSError(f"Windows sound error {result & 0xFFFFFFFF:#x}")
        return result

    def _call(self, thing, number, *args):
        """Calls one function of a Windows object, by its place in the object's list of functions."""
        c = self.c
        table = c.cast(thing, c.POINTER(c.POINTER(c.c_void_p))).contents
        kinds = [type(a) if isinstance(a, c._SimpleCData) else c.c_void_p for a in args]
        return c.WINFUNCTYPE(c.c_long, c.c_void_p, *kinds)(table[number])(thing, *args)

    def _get(self, thing, number, *args):
        """The same, for a function that gives another object."""
        out = self.c.c_void_p()
        self._ok(self._call(thing, number, *args, self.c.byref(out)))
        return out

    def _default(self):
        return self._get(self.finder, 4, self.c.c_int(0), self.c.c_int(0))  # GetDefaultAudioEndpoint: output, ordinary sounds

    def _name(self, device):
        text = self._get(device, 5)  # GetId
        try:
            return self.c.wstring_at(text.value)
        finally:
            self.ole.CoTaskMemFree(text)

    def _open(self, name):
        c, all_ = self.c, self.c.c_uint32(23)  # any way of running the object
        self.finder = c.c_void_p()
        self._ok(self.ole.CoCreateInstance(self._id("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), None, 1,
                                           self._id("{A95664D2-9614-4F35-A746-DE8DB63617E6}"), c.byref(self.finder)))
        self.device = self._get(self.finder, 5, c.c_wchar_p(name)) if name else self._default()  # GetDevice
        self.volume = self._get(self.device, 3, self._id("{5CDF2C82-841E-4546-9722-0CF74078229A}"), all_, None)
        self.name = self._name(self.device)
        if name:
            return
        for what, kind in (("meter", "{C02216F6-8C67-4B5B-9D00-D008E73E0064}"),
                           ("programs", "{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")):
            try:
                setattr(self, what, self._get(self.device, 3, self._id(kind), all_, None))
            except OSError:
                pass  # then loud() does without it
        # AUTOCONVERTPCM and SRC_DEFAULT_QUALITY: Windows changes the sound to the form that _start asks for
        change = 0x80000000 | 0x08000000
        if self.apart:
            for flags in (change, 0):  # some versions of Windows refuse the first one here
                try:
                    self.client = self._all_programs()
                    return self._start(flags)
                except (OSError, AttributeError) as problem:  # AttributeError: a Windows without it
                    self.why = str(problem).split()[-1] if isinstance(problem, OSError) else "old"
                    self._drop()
            self.apart = False
        self.client = self._get(self.device, 3, self._id("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}"), all_, None)  # Activate
        self._start(change)

    def _all_programs(self):
        """The sound of every program except LaPad, on its way to the speakers. Windows opens it in the background, and calls
        an object of ours when it's ready, so this makes the smallest one that it accepts."""
        c = self.c
        start = c.WinDLL("mmdevapi").ActivateAudioInterfaceAsync
        start.argtypes, start.restype = (c.c_wchar_p, c.c_void_p, c.c_void_p, c.c_void_p, c.c_void_p), c.c_long
        ready = threading.Event()
        known = [bytes(self._id(i)) for i in ("{00000000-0000-0000-C000-000000000046}",    # IUnknown
                                              "{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}",    # may be called on any thread
                                              "{41D949AB-9862-444A-80F6-C261334DA5EB}")]   # tell me when it's ready

        def query(me, kind, out):
            yes = c.string_at(kind, 16) in known
            c.cast(out, c.POINTER(c.c_void_p))[0] = me if yes else None
            return 0 if yes else -2147467262  # E_NOINTERFACE

        def done(me, job):
            ready.set()
            return 0

        three, one, two = (c.WINFUNCTYPE(c.c_long, *[c.c_void_p] * n) for n in (3, 1, 2))
        calls = three(query), one(lambda me: 1), one(lambda me: 1), two(done)
        table = (c.c_void_p * 4)(*[c.cast(f, c.c_void_p).value for f in calls])
        me = (c.c_void_p * 1)(c.addressof(table))
        kept.append((calls, table, me))  # Windows may still hold it later on, so it stays as long as LaPad runs

        class Choice(c.Structure):  # a PROPVARIANT with a BLOB in it
            _fields_ = [("kind", c.c_uint16), ("empty", c.c_uint16 * 3), ("size", c.c_uint32), ("data", c.c_void_p)]

        what = c.create_string_buffer(struct.pack("<III", 1, os.getpid(), 1), 12)  # by program, LaPad, all except that one
        choice, job = Choice(65, size=12, data=c.addressof(what)), c.c_void_p()
        self._ok(start("VAD\\Process_Loopback", self._id("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}"), c.byref(choice), me,
                       c.byref(job)))
        try:
            if not ready.wait(3):
                raise OSError("Windows sound error late")
            result = c.c_long()
            client = self._get(job, 3, c.byref(result))  # GetActivateResult
            self._ok(result.value)
            return client
        finally:
            self._call(job, 2)

    def _start(self, flags):
        c = self.c
        # plain numbers, 2 channels, bytes a second, bytes a frame, bits a sample
        form = c.create_string_buffer(struct.pack("<HHIIHHH", 1, 2, RATE, RATE * 4, 4, 16, 0))
        # LOOPBACK: what is played, not a microphone. EVENTCALLBACK: tell when there is more
        flags = c.c_uint32(0x00020000 | 0x00040000 | flags)
        self._ok(self._call(self.client, 3, c.c_int(0), flags, c.c_int64(1_000_000), c.c_int64(0), form, None))  # Initialize
        self.event = self.kernel.CreateEventW(None, False, False, None)
        self._ok(self._call(self.client, 13, c.c_void_p(self.event)))  # SetEventHandle
        self.capture = self._get(self.client, 14, self._id("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}"))  # GetService
        self._ok(self._call(self.client, 10))  # Start

    def read(self):
        """The new sound, or nothing. Waits up to 10 ms, because some sound drivers never tell when there is more."""
        c = self.c
        self.kernel.WaitForSingleObject(self.event, 10)
        parts = []
        while True:
            data, frames, flags = c.c_void_p(), c.c_uint32(), c.c_uint32()
            self._ok(self._call(self.capture, 3, c.byref(data), c.byref(frames), c.byref(flags), None, None))  # GetBuffer
            if not frames.value:
                return b"".join(parts)
            size = frames.value * 4
            parts.append(bytes(size) if flags.value & 2 else c.string_at(data, size))  # 2: silent, whatever is in there
            self._ok(self._call(self.capture, 4, frames))  # ReleaseBuffer

    def hush(self, on):
        """Mute the laptop, or give it its sound back. Speakers that the person muted are left alone."""
        if on == self.hushed:
            return
        if on:
            muted = self.c.c_int()
            self._ok(self._call(self.volume, 15, self.c.byref(muted)))  # GetMute
            if muted.value:
                return
            if note:
                note.parent.mkdir(parents=True, exist_ok=True)
                note.write_text(self.name, encoding="utf-8")
        self.hushed = on
        self._ok(self._call(self.volume, 14, self.c.c_int(on), None))  # SetMute
        if not on and note:
            note.unlink(missing_ok=True)

    def loud(self):
        """Is the laptop playing something, whatever its volume is?"""
        c, peak = self.c, self.c.c_float()
        if self.meter:
            self._ok(self._call(self.meter, 3, c.byref(peak)))  # GetPeakValue
        if peak.value > 0.003 or not self.programs:
            return peak.value > 0.003
        # muting may silence that meter too, so also look at the one of each program
        count = c.c_int()
        try:
            every = self._get(self.programs, 5)  # GetSessionEnumerator
        except OSError:
            return False
        try:
            self._ok(self._call(every, 3, c.byref(count)))  # GetCount
            for i in range(count.value):
                parts = []
                try:
                    parts.append(self._get(every, 4, c.c_int(i)))  # GetSession
                    parts.append(self._get(parts[0], 0, self._id("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")))  # its volume
                    parts.append(self._get(parts[0], 0, self._id("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")))  # its meter
                    volume, muted = c.c_float(), c.c_int()
                    self._ok(self._call(parts[1], 4, c.byref(volume)))  # GetMasterVolume
                    self._ok(self._call(parts[1], 6, c.byref(muted)))  # GetMute
                    self._ok(self._call(parts[2], 3, c.byref(peak)))
                    if peak.value * volume.value > 0.003 and not muted.value:
                        return True
                except OSError:
                    pass  # that program just closed
                finally:
                    for part in parts:
                        self._call(part, 2)
            return False
        finally:
            self._call(every, 2)

    def moved(self):
        """Did the laptop switch to other speakers or headphones?"""
        device = self._default()
        try:
            return self._name(device) != self.name
        finally:
            self._call(device, 2)

    def _drop(self):
        """Let go of the copy of the sound."""
        if self.client and self.capture:
            self._call(self.client, 11)  # Stop
        for thing in (self.capture, self.client):
            if thing:
                self._call(thing, 2)  # Release
        if self.event:
            self.kernel.CloseHandle(self.event)
        self.client = self.capture = self.event = None

    def close(self):
        try:
            self.hush(False)
        except OSError:  # they were unplugged while they were muted. The note stays, and LaPad tries again when it opens
            pass
        self._drop()
        for thing in (self.programs, self.meter, self.volume, self.device, self.finder):
            if thing:
                self._call(thing, 2)
        if self.ready:
            self.ole.CoUninitialize()
        self.finder = self.device = self.volume = self.meter = self.programs = None
        self.ready = False


def restore():
    """Give the speakers their sound back if LaPad was stopped while it had muted them."""
    def job():
        try:
            speakers = Speakers(note.read_text(encoding="utf-8"))
            speakers.hushed = True
            speakers.close()
        except (OSError, ValueError):
            pass  # not there now, so it tries again the next time

    if works and note and note.exists():
        thread = threading.Thread(target=job, daemon=True)
        thread.start()
        thread.join(3)


def finish():
    """Wait until the laptop has its sound back, before LaPad closes."""
    for ear in list(ears):
        ear.over.set()
    for ear in list(ears):
        ear.thread.join(1)


class Ear:
    """Listens on its own thread and sends the sound to the device, for as long as that wants it.
    alone: mute the laptop meanwhile. It can be changed at any time.
    tell hears "on" while both play, "alone" while the laptop is muted, "both" and why if the laptop can't send its sound while
    it is muted, so it isn't, and "none" while it has no speakers or headphones."""

    def __init__(self, send, tell, source=None, alone=False):
        self.alone = alone
        self.send, self.tell, self.source = send, tell, source or Speakers
        self.loop, self.pieces, self.more = asyncio.get_running_loop(), deque(maxlen=WAITING), asyncio.Event()
        self.over = threading.Event()
        self.task = asyncio.ensure_future(self._ship())
        self.thread = threading.Thread(target=self._listen, daemon=True)
        ears.append(self)
        self.thread.start()

    def stop(self):
        self.over.set()
        self.task.cancel()

    def _put(self, piece):
        self.pieces.append(piece)
        self.more.set()

    def _say(self, state):
        if not self.over.is_set():
            self.tell(state)

    async def _ship(self):
        try:
            while True:
                await self.more.wait()
                self.more.clear()
                while self.pieces:
                    await self.send(self.pieces.popleft())
        except ConnectionError:
            self.over.set()  # the device left

    def _hand(self, fn, *args):
        try:
            self.loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:
            self.over.set()  # LaPad is closing

    def _listen(self):
        try:
            self._try()
        finally:
            ears.remove(self)

    def _try(self):
        place, state, self.apart, self.why = 0, None, True, ""
        while not self.over.is_set():
            speakers = None
            try:
                speakers = self.source(apart=self.apart)
                state = "on"
                self._hand(self._say, state)
                place = self._follow(speakers, place)
            except OSError:  # they were unplugged, or there are none
                if speakers is None and state != "none":
                    state = "none"
                    self._hand(self._say, state)
                self.over.wait(1)
            finally:
                if speakers:
                    speakers.close()

    def _follow(self, speakers, place):
        """Until it is over or the laptop switches to other speakers. Gives the place to go on from."""
        rest, last, looked, quiet, size = b"", time.monotonic(), time.monotonic(), 0, PIECE * 4
        alone, checked, deaf, heard = False, time.monotonic(), 0, False
        self.why = speakers.why or self.why
        while not self.over.is_set():
            if alone != self.alone:
                alone, deaf = self.alone, 0
                speakers.hush(alone)
                self._hand(self._say, "alone" if alone else "on")
            new, now = speakers.read(), time.monotonic()
            if (speakers.apart or alone) and deaf < DEAF:  # does the laptop play something that doesn't arrive here?
                heard = heard or new.count(0) < len(new)
                if now - checked > 0.25:
                    deaf = 0 if heard or not speakers.loud() else deaf + 1
                    checked, heard = now, False
                    if deaf == DEAF and speakers.apart:  # a few programs, such as Teams, are silent there
                        self.apart, self.why = False, "silent"
                        break
                    if deaf == DEAF:  # and this copy is silent because the laptop is muted
                        speakers.hush(False)
                        self._hand(self._say, f"both {self.why}")
            if new:
                rest, last = rest + new, now
            elif rest and now - last > 0.03:  # nothing plays any more, so send the last bit too
                rest += bytes(size - len(rest) % size)
            while len(rest) >= size:
                piece, rest = rest[:size], rest[size:]
                quiet = 0 if piece.count(0) < size else quiet + 1
                if quiet <= QUIET:
                    self._hand(self._put, head(place) + piece)
                place += 1
            if now - looked > 1:
                looked = now
                if speakers.moved():
                    break
        return place + 1  # leaves a gap, so the device doesn't glue the two together
