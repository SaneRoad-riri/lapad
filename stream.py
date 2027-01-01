"""Livestream mode: hides the LaPad window and what is typed on the iPad, and gives OBS a clean picture of the laptop.

The picture is a small website that only this laptop can open, for a Browser source in OBS. Its link holds a secret, so
other websites open on this laptop can't watch along. While the person types on the iPad, or taps Cover there, no new
picture leaves this file: viewers keep the last one from before.
"""
import asyncio, contextlib, hmac, sys, time

from aiohttp import WSMsgType, web

import lapad

COVERS = {"Still picture": "still", "Blur": "blur", "Cover card": "card"}  # what viewers see during typing
SOURCES = ("OBS on the laptop", "The iPad itself")
WIDTH, QUALITY, FPS = 1920, 80, 30
MOST = 4          # pages that may show the picture at once
QUIET = 5         # seconds after the last letter from an iPad page that doesn't say when its keyboard closes
POINTER = 3       # seconds the ring stays after the Pencil last moved


def cloak(window, on):
    """Keep a window out of recordings and streams, or let it be seen again. Tells how well that worked."""
    if sys.platform != "win32" or not window:
        return "seen"
    import ctypes
    from ctypes import wintypes as w
    user = ctypes.WinDLL("user32")
    user.SetWindowDisplayAffinity.argtypes, user.SetWindowDisplayAffinity.restype = (w.HWND, w.DWORD), w.BOOL
    if not on:
        user.SetWindowDisplayAffinity(window, 0)
        return "seen"
    if user.SetWindowDisplayAffinity(window, 0x11):  # not there at all, from Windows 10 version 2004
        return "hidden"
    return "black" if user.SetWindowDisplayAffinity(window, 0x1) else "seen"  # older: a black box


class Stream:
    """Lives as long as LaPad is open. Everything here runs on the thread of the server."""

    def __init__(self, port, changed):
        self.port, self.changed = port, changed  # changed is called with the state each time it is different
        self.on, self.source, self.cover, self.key, self.paint = False, SOURCES[0], "still", "", {}
        self.typing = self.covered = False
        self.app = self.window = self.runner = self.maker = self.told = None
        self.trouble, self.hidden_window = "", "seen"
        self.turn = 0                  # goes up whenever something is hidden or shown
        self.wrote = 0.0               # when a page that doesn't tell about its keyboard last typed
        self.picture, self.count = None, 0
        self.point, self.pointed = None, 0.0
        self.opening = asyncio.Lock()
        self.viewers = set()           # an event for each, set when there is something new

    # what the window and the iPad page are told

    @property
    def show(self):
        """What viewers get: live, still, blur or card."""
        if not self.on or self.covered:
            return "card"
        return self.cover if self.typing else "live"

    @property
    def link(self):
        return f"http://127.0.0.1:{self.port}/{self.key}" if self.runner else ""

    def state(self):
        return {"on": self.on, "window": self.hidden_window, "viewers": len(self.viewers), "link": self.link, "trouble": self.trouble,
                "picture": "off" if not self.on else "covered" if self.covered else "typing" if self.typing else "live"}

    def for_page(self):
        return {"on": self.on, "self": self.source == SOURCES[1], "cover": self.cover, "covered": self.covered}

    def tell(self):
        now = self.state()
        if now != self.told:
            self.told = now
            self.changed(now)
        self.wake()

    def wake(self):
        for viewer in self.viewers:
            viewer.set()

    # what changes it

    async def set(self, on, source, cover, key, paint):
        """The choices in the window."""
        self.turn += on != self.on
        if not on:
            self.typing = self.covered = False
        self.on, self.source, self.cover, self.key, self.paint = on, source, COVERS[cover], key, paint
        self.hidden_window = cloak(self.window, on)
        async with self.opening:
            if on and not self.runner:  # it stays until LaPad closes, so that OBS finds it again by itself
                await self.open()
        self.tell()
        await self.tell_page()

    def attach(self, window):
        """The LaPad window is there. On Windows this is its handle."""
        self.window, self.hidden_window = window, cloak(window, self.on)
        self.tell()

    async def hide(self, covered):
        """Cover the stream, or show it again. Showing also ends typing, for when the iPad left in the middle of it."""
        self.turn += 1
        self.covered = bool(covered) and self.on
        if not covered:
            self.typing = False
        self.tell()
        await self.tell_page()

    async def tell_page(self):
        ws = self.app and self.app.live
        if ws and not ws.closed:
            try:
                await ws.send_json({"t": "stream", **self.for_page()})
                self.app.screen.last = None  # it may have skipped pictures, so it gets one again
            except ConnectionError:
                pass  # the iPad left

    def came(self):
        """An iPad connected. Its keyboard is closed, but a stream that was covered stays covered."""
        self.typing = False
        self.turn += 1
        self.tell()

    def heard(self, m):
        """A message from the iPad, before anything is done with it, so that nothing typed is ever in the picture."""
        kind = m.get("t")
        if kind == "typing":
            self.typing, self.wrote = bool(m.get("on")) and self.on, 0.0
        elif kind == "cover":
            self.covered = bool(m.get("on")) and self.on
        elif kind == "text" and self.on and (not self.typing or self.wrote):
            self.typing, self.wrote = True, time.monotonic()
        else:
            if kind in ("path", "move", "down"):
                with contextlib.suppress(LookupError, TypeError, ValueError):  # not a message the page sends
                    x, y = m["p"][-1][:2] if kind == "path" else (m["x"], m["y"])
                    self.point, self.pointed = [min(1.0, max(0.0, float(n))) for n in (x, y)], time.monotonic()
                self.wake()
            return
        self.turn += 1
        self.tell()

    # the picture

    async def open(self):
        site = web.Application()
        site.add_routes([web.get("/{key}", self.page), web.get("/{key}/logo.png", self.logo), web.get("/{key}/live", self.watch)])
        runner = web.AppRunner(site, access_log=None, shutdown_timeout=1)
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", self.port).start()
        except OSError:
            await runner.cleanup()
            self.trouble = f"The picture for OBS couldn't start, because another program uses port {self.port}."
            return
        self.runner, self.trouble = runner, ""

    async def close(self):
        runner, self.runner = self.runner, None
        if self.maker:
            self.maker.cancel()
        if runner:
            await runner.cleanup()

    def check(self, request):
        """Only somebody with the link, and by this exact address, so that no website can reach it under another name."""
        if request.host != f"127.0.0.1:{self.port}" or not self.key \
                or not hmac.compare_digest(request.match_info["key"].encode(), self.key.encode()):
            raise web.HTTPNotFound()

    async def page(self, request):
        self.check(request)
        return web.Response(text=PAGE, content_type="text/html", headers={
            "Cache-Control": "no-store", "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer", "Cross-Origin-Resource-Policy": "same-origin",
            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self'; "
            f"connect-src ws://127.0.0.1:{self.port}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})

    async def logo(self, request):
        self.check(request)
        return web.FileResponse(lapad.ICON, headers={"X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin"})

    async def watch(self, request):
        self.check(request)
        if request.headers.get("Origin") != f"http://127.0.0.1:{self.port}":
            raise web.HTTPForbidden()
        if len(self.viewers) >= MOST:
            raise web.HTTPServiceUnavailable()
        news, ready = asyncio.Event(), asyncio.Event()  # ready: the page has drawn the last picture
        news.set(), ready.set()
        ws = web.WebSocketResponse(heartbeat=5, max_msg_size=1024, compress=False)
        self.viewers.add(news)
        feeder = None
        try:
            await ws.prepare(request)
            self.tell()
            if not self.maker or self.maker.done():
                self.maker = asyncio.create_task(self.make())
            feeder = asyncio.create_task(self.feed(ws, news, ready))
            async for message in ws:
                if message.type == WSMsgType.TEXT:
                    ready.set()
                    news.set()
        finally:
            self.viewers.discard(news)
            if feeder:
                feeder.cancel()
            self.tell()
        return ws

    async def feed(self, ws, news, ready):
        """One page. It always gets the newest picture, so a slow one skips some and is never late."""
        look = point = count = None
        try:
            while not ws.closed:
                await news.wait()
                news.clear()
                now = {"t": "look", "show": self.show, "paint": self.paint}
                if now != look:
                    look = now
                    await ws.send_json(now)
                spot = self.point if self.show == "live" and time.monotonic() - self.pointed < POINTER else None
                if spot != point:
                    point = spot
                    await ws.send_json({"t": "point", "at": spot})
                # a page that comes while something is hidden gets the card and no picture, because it has none from before
                if self.picture and self.count != count and self.show == "live" and ready.is_set():
                    ready.clear()
                    count = self.count
                    await ws.send_bytes(self.picture)
        except ConnectionError:
            pass

    async def make(self):
        """Take the pictures, for as long as anybody watches. Not the ones of the iPad, which may be zoomed in or on slow Wi-Fi."""
        screen, due, fresh = lapad.Screen(self.app.screen.index if self.app else 1, WIDTH, QUALITY), 0.0, True
        try:
            while self.viewers:
                now = time.monotonic()
                if self.wrote and now - self.wrote > QUIET:
                    self.typing, self.wrote = False, 0.0
                    self.turn += 1
                    self.tell()
                if self.point and now - self.pointed > POINTER:
                    self.point = None
                    self.wake()
                if self.show != "live":
                    fresh = True
                    await asyncio.sleep(0.03)
                    continue
                turn, index = self.turn, self.app.screen.index if self.app else 1
                fresh, screen.index = fresh or index != screen.index, index
                try:
                    shot = await screen.shot(fresh, due)
                    data = await screen.pack(shot) if shot else None
                except (Exception, SystemExit):  # the screen is locked, or that monitor is gone
                    await asyncio.sleep(1)
                    continue
                due = max(due + 1 / FPS, time.perf_counter())
                if turn != self.turn:  # typing began while this picture was taken, so it may show some of it
                    fresh = True
                elif data:
                    fresh, self.picture, self.count = False, data[8:], self.count + 1  # without the part that says where it is zoomed in
                    self.wake()
        finally:
            self.picture = None
            screen.pool.shutdown(wait=False)
            screen.packer.shutdown(wait=False)


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>LaPad for OBS</title>
<style>
:root{--side:#2a181e;--card:#3a262d;--text:#eadcdf;--strong:#dc9aa9}
*{box-sizing:border-box}
html,body{margin:0;height:100%;overflow:hidden;background:#000;color:var(--text);font:600 3.4vw "Segoe UI",system-ui,sans-serif}
#all{position:fixed;inset:0;display:grid;place-items:center;grid-template:100%/100%}
canvas{max-width:100%;max-height:100%;display:block}
.blur canvas{filter:blur(3.2vw) brightness(.7)}
#ring{position:fixed;width:20px;height:20px;margin:-10px;border:2px solid #fff;border-radius:50%;box-shadow:0 0 0 1.5px #0008;display:none}
#pill,#words{display:none;position:fixed}
.still #pill{display:flex;align-items:center;gap:.8vw;left:2.5vw;bottom:2.5vw;padding:.7vw 1.7vw;border-radius:3vw;background:var(--side);font-size:1.8vw}
#pill i{width:.9vw;height:.9vw;border-radius:50%;background:var(--strong)}
.blur #words{display:block}
#card{position:fixed;inset:0;display:none;place-content:center;justify-items:center;gap:2vw;background:var(--side)}
#card svg{position:absolute;inset:auto 0 0;width:100%;height:28%;color:var(--card);z-index:-1}
#card img{width:11vw;height:11vw;border-radius:2.6vw}
.card #card{display:grid;z-index:1}
</style></head><body class="card">
<div id="all"><canvas id="c" width="16" height="9"></canvas><p id="words">Back in a moment</p></div>
<div id="ring"></div><div id="pill"><i></i>Typing</div>
<div id="card"><svg viewBox="0 -60 1600 310" preserveAspectRatio="none"><path fill="currentColor" d="M0 60C300-80 420 160 760 50S1300-40 1600 80V250H0z"/></svg><img src="" alt=""><span>Back in a moment</span></div>
<script>
const $=i=>document.getElementById(i),c=$('c'),x=c.getContext('2d',{alpha:false}),here=location.pathname.replace(/[/]$/,'');
document.querySelector('img').src=here+'/logo.png';
let have=false,show='card';
/* without a picture from before, there is nothing to keep still or to blur */
const dress=()=>{document.body.className=show==='live'||have?show:'card'};
const start=()=>{const s=new WebSocket('ws://'+location.host+here+'/live');s.binaryType='blob';
 s.onmessage=async e=>{
  if(typeof e.data==='string'){const m=JSON.parse(e.data);
   if(m.t==='look'){show=m.show;dress();
    for(const n of['side','card','text','strong'])/^#[0-9a-f]{6}$/.test(m.paint[n])?document.documentElement.style.setProperty('--'+n,m.paint[n]):document.documentElement.style.removeProperty('--'+n)}
   if(m.t==='point'){const b=c.getBoundingClientRect();$('ring').style.cssText=m.at?`display:block;left:${b.left+m.at[0]*b.width}px;top:${b.top+m.at[1]*b.height}px`:''}
   return}
  try{const im=await createImageBitmap(e.data);if(c.width!==im.width||c.height!==im.height){c.width=im.width;c.height=im.height}x.drawImage(im,0,0);im.close();have=true}
  finally{if(s.readyState===1)s.send('drawn')}};
 s.onclose=()=>{show='card';have=false;$('ring').style.cssText='';dress();setTimeout(start,1000)}};
start();
</script></body></html>
"""
