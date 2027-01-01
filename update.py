"""Finds a newer LaPad on GitHub and, only after a click, downloads and installs it.

How it knows that a download is the real one: GitHub works out the SHA-256 fingerprint of every file when it is added to
a release, and the list of releases has it. LaPad reads that list from GitHub over HTTPS, from this one repository, and
runs a download only if its fingerprint is the same. So a damaged or swapped download never runs. It can't tell if the
file on GitHub itself is bad: whoever can publish releases there can publish an update.

What the window shows is in self.state, and every change of it goes to the window too. "step" is one of
none, offer, page, loading, checking, ready, closing, failed, done.
"""
import asyncio, hashlib, json, os, re, shutil, ssl, subprocess, sys, tempfile, zipfile
from pathlib import Path

import aiohttp
import certifi

import lapad

REPO = "SaneRoad-riri/lapad"
RELEASES = f"https://github.com/{REPO}/releases"
NEWS = f"https://api.github.com/repos/{REPO}/releases?per_page=20"  # "latest" would leave out the beta versions
FILES = RELEASES + "/download"
SETUP = "LaPad-Setup.exe"
SMALLEST, BIGGEST = 1_000_000, 300_000_000  # bytes. Anything else is not a LaPad installer
ROOM = 700_000_000  # free space it takes to download, unpack and install
FOLDER = "LaPad-update-"
GONE = "That version isn't on GitHub anymore."


class Trouble(Exception):
    """Something to tell the person, in words they can use."""


def number(tag):
    """v1.8.0 as (1, 8, 0), or nothing for any other kind of name."""
    found = re.fullmatch(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})", str(tag), re.ASCII)
    return tuple(map(int, found.groups())) if found else ()


def spoken(version):
    return ".".join(map(str, version))


def newest(releases):
    """The newest release that is out, as its version and what GitHub says about it."""
    out = [(number(one.get("tag_name")), one) for one in releases if not one.get("draft")]
    return max((one for one in out if one[0]), key=lambda one: one[0], default=((), {}))


def pick(release, version):
    """The installer in a release as (name, bytes, fingerprint), or None. Some releases have it only inside a zip."""
    for name in (SETUP, f"LaPad-Setup-{spoken(version)}.zip"):
        for file in release.get("assets") or ():
            mark = re.fullmatch(r"sha256:([0-9a-f]{64})", str(file.get("digest")))
            if file.get("name") == name and file.get("state") == "uploaded" and mark:
                if SMALLEST <= int(file.get("size") or 0) <= BIGGEST:
                    return name, int(file["size"]), mark[1]
    return None


def installed():
    """True if LaPad-Setup.exe put this LaPad here. A copy that runs from Python can't be updated by it."""
    return sys.platform == "win32" and getattr(sys, "frozen", False) and Path(sys.executable).with_name("unins000.exe").exists()


def fingerprint(path):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() if sys.version_info >= (3, 11) else hashlib.sha256(file.read()).hexdigest()


def unpack(path):
    """The installer out of its zip, next to it."""
    try:
        with zipfile.ZipFile(path) as box:
            inside = [one for one in box.infolist() if one.filename.split("/")[-1] == SETUP]
            if len(inside) != 1 or not SMALLEST <= inside[0].file_size <= BIGGEST:
                raise Trouble("The download has no LaPad installer in it.")
            with box.open(inside[0]) as file, open(path.with_name(SETUP), "xb") as out:
                shutil.copyfileobj(file, out)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError):
        raise Trouble("The download can't be opened.")
    return path.with_name(SETUP)


def run(setup):
    """Start the installer. It waits until this LaPad is closed, and opens the new one when it is finished."""
    # the new LaPad must not find the settings that PyInstaller made for this one
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI")) and k not in ("TCL_LIBRARY", "TK_LIBRARY")}
    clean["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    kernel = None
    if sys.platform == "win32":
        import ctypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.SetDllDirectoryW(None)  # or the installer would look for Windows' own files in LaPad's folder
    try:
        return subprocess.Popen([str(setup), "/SILENT", "/NOCANCEL", "/NORESTART", f"/UPDATEFROM={os.getpid()}"],
                                cwd=setup.parent, env=clean)
    finally:
        if kernel and hasattr(sys, "_MEIPASS"):
            kernel.SetDllDirectoryW(sys._MEIPASS)


class Updater:
    """All of it runs on the engine's loop. tell gets every new state, and busy says if a device is connected."""

    def __init__(self, tell, busy, note):
        self.tell, self.busy, self.note = tell, busy, note  # note: the file that remembers which update was started
        self.state = {"step": "none"}
        self.found = self.setup = self.job = None  # the version, release and file on offer, and the installer that is ready

    def become(self, step, version=(), **more):
        self.state = {"step": step, "version": spoken(version), "now": lapad.VERSION, **more}
        self.tell(dict(self.state))

    def working(self):
        return self.state["step"] in ("loading", "checking", "ready", "closing")

    # looking
    async def web(self):
        trust = ssl.create_default_context()
        trust.load_verify_locations(certifi.where())
        return aiohttp.ClientSession(trust_env=True, connector=aiohttp.TCPConnector(ssl=trust), headers={"User-Agent": "LaPad"},
                                     timeout=aiohttp.ClientTimeout(total=None, sock_connect=20, sock_read=30))

    async def look(self, web):
        """Ask GitHub for the newest version. Nothing is downloaded, and nothing about you is sent."""
        async with web.get(NEWS, headers={"Accept": "application/vnd.github+json"}, timeout=aiohttp.ClientTimeout(total=20)) as answer:
            answer.raise_for_status()
            version, release = newest(await answer.json())
        self.found = (version, pick(release, version)) if version > number(lapad.VERSION) else None

    async def check(self):
        """Look for a newer version, quietly: without internet it just asks again later."""
        try:
            async with await self.web() as web:
                await self.look(web)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, AttributeError, TypeError):
            return
        if not self.working():
            self.offer()

    def offer(self):
        if not self.found:
            return self.become("none") if self.state["step"] in ("offer", "page", "failed") else None
        version, file = self.found
        if self.state["step"] == "failed" and self.state["version"] == spoken(version):
            return  # keep saying what went wrong. The person can try again from there
        if installed() and file:
            self.become("offer", version, size=round(file[1] / 1e6))
        else:
            self.become("page", version, why="python" if not installed() else "missing")

    # updating, only after a click
    def start(self):
        if self.state["step"] in ("offer", "failed") and installed():
            version = number(self.state["version"])
            self.become("loading", version, part=0)  # at once, so that a second click does nothing
            self.job = asyncio.ensure_future(self.fetch(version))

    async def fetch(self, version):
        folder = None
        try:
            async with await self.web() as web:
                await self.look(web)  # again, because the list may be hours old
                if not self.found:
                    raise Trouble(GONE)
                version, file = self.found
                if not file:
                    return self.offer_again()
                folder = Path(tempfile.mkdtemp(prefix=FOLDER))  # new and empty, so nothing else can be next to the installer
                if shutil.disk_usage(folder).free < ROOM:
                    raise Trouble("There isn't enough free space on this laptop. LaPad needs about 700 MB.")
                path = await self.download(web, version, file, folder)
            self.become("checking", version)
            if await asyncio.to_thread(fingerprint, path) != file[2]:
                raise Trouble("The download isn't the same as the file on GitHub, so LaPad deleted it.")
            setup = path if path.name == SETUP else await asyncio.to_thread(unpack, path)
            self.setup = version, setup, await asyncio.to_thread(fingerprint, setup)
            folder = None  # keep it
            if self.busy():
                self.become("ready", version)  # someone is drawing. The person says when
            else:
                await self.install()
        except asyncio.CancelledError:
            self.offer_again()
        except Trouble as e:
            self.become("failed", version, why=str(e))
        except (aiohttp.ClientError, asyncio.TimeoutError):
            self.become("failed", version, why="The download stopped. Check the internet, then try again.")
        except (OSError, ValueError, AttributeError, TypeError):
            self.become("failed", version, why="LaPad couldn't download the update. Try again later.")
        finally:
            if folder:
                shutil.rmtree(folder, ignore_errors=True)

    def offer_again(self):
        self.state = {"step": "offer"}  # so that offer() also takes it away if there is nothing anymore
        self.offer()

    async def download(self, web, version, file, folder):
        """The address is put together here, so a changed list can't send it to another place."""
        name, size, _ = file
        path, have, part = folder / name, 0, 0
        async with web.get(f"{FILES}/v{spoken(version)}/{name}") as answer:
            answer.raise_for_status()
            with open(path, "xb") as out:
                async for piece in answer.content.iter_chunked(1 << 16):
                    have += len(piece)
                    if have > size:
                        break  # too long, so the fingerprint won't be right either
                    out.write(piece)
                    if have * 100 // size > part:
                        part = have * 100 // size
                        self.become("loading", version, part=part)
        return path

    def cancel(self):
        """Stop the download, or put off an update that is ready."""
        if self.state["step"] in ("loading", "checking") and self.job:
            self.job.cancel()
        elif self.state["step"] == "ready":
            shutil.rmtree(self.setup[1].parent, ignore_errors=True)
            self.setup = None
            self.offer_again()

    async def install(self):
        """Start the installer. At "closing" the window has to close LaPad, because the installer waits for that."""
        if not self.setup:
            return
        (version, setup, mark), self.setup = self.setup, None
        self.become("closing", version)
        try:
            if await asyncio.to_thread(fingerprint, setup) != mark:  # it may have been waiting for a while
                raise Trouble("The download was changed on this laptop, so LaPad deleted it.")
            self.remember(version)
            started = await asyncio.to_thread(run, setup)
            for _ in range(10):  # an antivirus may stop it right away. Then LaPad stays open
                await asyncio.sleep(0.2)
                if started.poll() is not None:
                    raise OSError("the installer stopped")
        except (Trouble, OSError) as e:
            self.note.unlink(missing_ok=True)
            shutil.rmtree(setup.parent, ignore_errors=True)
            return self.become("failed", version, why=str(e) if isinstance(e, Trouble) else
                               "Windows didn't let the installer start. You can get it from the download page.")
        self.become("closing", version, now_close=True)

    # after LaPad opens again
    def remember(self, version):
        self.note.parent.mkdir(parents=True, exist_ok=True)
        self.note.write_text(json.dumps(spoken(version)))

    def look_back(self):
        """Say how the last update went, once."""
        try:
            version = number(json.loads(self.note.read_text()))
            self.note.unlink()
        except (OSError, ValueError):
            return
        if version and version <= number(lapad.VERSION):
            self.become("done", number(lapad.VERSION))
        elif version:
            self.become("failed", version, why="The update didn't finish. This is still the version you had.")

    async def tidy(self):
        """Delete old downloads, after the installer that opened this LaPad has let go of its file."""
        await asyncio.sleep(20)
        for old in Path(tempfile.gettempdir()).glob(FOLDER + "*"):
            if not self.working():
                shutil.rmtree(old, ignore_errors=True)
