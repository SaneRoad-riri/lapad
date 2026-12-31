<p align="center">
  <img src="docs/lapad.png" width="100%" alt="LaPad: a drawing of a cat on a laptop, and the same screen on an iPad with LaPad's buttons below it">
</p>

<p align="center">
  <a href="https://github.com/SaneRoad-riri/lapad/releases"><b>Download the beta</b></a> &nbsp;·&nbsp;
  <a href="#install">Install</a> &nbsp;·&nbsp;
  <a href="#use-it">Use it</a> &nbsp;·&nbsp;
  <a href="#safety">Safety</a> &nbsp;·&nbsp;
  <a href="#how-it-works">How it works</a>
</p>

LaPad shows your laptop's screen on your iPad and lets you draw, click, scroll and type on it. The iPad opens it in Safari, so there is no app to install there.

- **Draw** in your laptop's own apps with Apple Pencil, with pressure on Windows
- **Type** on the laptop from the iPad's keyboard
- **Add a second screen** by using the iPad as an extra monitor on Windows
- **Connect** by scanning a code, then clicking Allow on the laptop
- **Make it yours** with a dark or light window and five app colors

> [!WARNING]
> **LaPad's connection is not encrypted unless you use [Tailscale](#encrypt-it-with-tailscale).** Whoever is connected can see and control your laptop. Use it on home Wi-Fi only, and read [Safety](#safety) first.

**This is an early beta.** It has been tried on one Windows laptop and one iPad (A16). See [what is tested](#what-is-tested).

## Install

### Windows

1. Install [Python 3.10 or newer](https://www.python.org/downloads/) and tick **Add python.exe to PATH**.
2. Download the LaPad zip from [Releases](https://github.com/SaneRoad-riri/lapad/releases), right-click it and choose **Extract All**.
3. Double-click `install-windows.bat`. The first setup needs internet and can take a few minutes.

LaPad is now on your desktop and in the Start menu. The files aren't signed, so Windows may show a warning. If the firewall asks, allow **Private networks** only.

To update, run `install-windows.bat` from the new version. To remove LaPad, delete its icons and the folder `%LOCALAPPDATA%\LaPad`.

### Mac (not tested yet)

1. Install [Python 3.10 or newer](https://www.python.org/downloads/), then download and unzip LaPad.
2. Open Terminal, type `bash ` (with a space), drag in `start-mac.command` and press Enter.
3. Under System Settings > Privacy & Security, allow Terminal in both **Screen Recording** and **Accessibility**, then start it again.

## Connect

<img src="docs/window.png" width="560" alt="The LaPad window on the laptop, with a QR code to scan, the address and a six-digit code">

1. Put the iPad on the same Wi-Fi and open LaPad on the laptop.
2. Scan the code with the iPad camera, or type the address into Safari.
3. On the laptop, click **Allow**. In the Terminal version, type `y` and press Enter.

You get a new code each time the iPad disconnects.

**To hide Safari's bars,** tap **Share**, then **Add to Home Screen**, and open LaPad from its icon. You type the code there instead of scanning it. If the laptop's address changes, add it again.

## Use it

| On the iPad | What it does |
| --- | --- |
| **Pencil** | Press to click, drag to draw. Once you use it, resting your hand does nothing. |
| **Fingers** | Turn off **Pencil only**. One finger clicks, two fingers scroll. |
| **Right click** | Tap the button, then tap the screen. |
| **Keyboard** | Tap where the text should go, then tap the button and type. Dictation, paste and handwriting with the Pencil work in the text box too. |
| **Next screen** | Shows up if the laptop has more than one screen. |
| **Arrow at the end of the bar** | Hides the buttons. Tap it again to bring them back. |
| **Smooth, A bit slow, Slow** | How quickly the laptop answers right now. With more than one screen, it is only a green, yellow or red dot. |

### Pencil pressure (Windows)

In LaPad's **Settings**, choose what the Pencil works as:

- **Mouse** for games and simple apps. This is the default.
- **Pen with pressure** for drawing apps. Pick a brush that supports pressure, such as the Paintbrush in Paint.NET 5.
- **Extra steady pen** to smooth shaky lines more. The line trails the Pencil a little.

### If it's slow

Choose **Faster** in LaPad's **Settings** and stay close to your Wi-Fi router.

<details>
<summary><b>Use the iPad as a second monitor (Windows)</b></summary>

LaPad shows any screen the laptop has, so give it an extra one:

1. From the free [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver/releases/latest), download **VirtualDriverControl** (the portable x64 `.exe`, for Intel and AMD laptops). Open it, install the driver, and set the display count to 1.
2. Press **Windows + P** and choose **Extend**.
3. Connect the iPad, then tap **Next screen**. If the button isn't there, disconnect and connect again, because LaPad looks for extra screens only when the iPad connects.

To move a window to the other screen, press **Windows + Shift + Left or Right arrow**. The driver's makers say to uninstall it before a major graphics driver update, then install it again.

On a Mac, use Sidecar, which is built in.

</details>

<details>
<summary><b>Run it without the app, or build an installer</b></summary>

On Windows, double-click `start-windows.bat` for a plain text version. These options work with it, such as `start-windows.bat --pressure`:

| Option | What it does |
| --- | --- |
| `--pressure` | The Pencil works as a pen with pressure. `--pressure 2` is extra steady. |
| `--width 1280 --quality 55` | Smaller pictures, for slow Wi-Fi |
| `--ip 100.x.y.z` | Uses this address, for example the one from Tailscale |

`tools\build-windows.bat` makes a version for laptops without Python. With [Inno Setup 6](https://jrsoftware.org/isdl.php) on your PATH, it makes an installer too. That version isn't signed, so Windows warns about it.

</details>

## Safety

Whoever is connected can see the laptop, control it, and type on it.

- Use it on home Wi-Fi with a good password, **never on school or cafe Wi-Fi**.
- **Without Tailscale, don't open or type passwords or banking while it runs.** Someone on the same Wi-Fi with the right tools could watch the connection or tamper with it, including what you type.
- Only allow a connection when you are the one connecting right now.
- Close LaPad on the laptop when you're done. In the Terminal version, press Ctrl+C.
- Never open its port on your router.

### Encrypt it with Tailscale

This is the recommended way. Everything between the two devices is encrypted, and it's free for personal use.

1. Install [Tailscale](https://tailscale.com/download) on the laptop and the iPad, and sign in to the same account on both.
2. Start LaPad. It should say **Encrypted with Tailscale**.
3. If it says it's not encrypted, copy the laptop's address from the Tailscale app (it starts with 100.) and run `start-windows.bat --ip` with that address.

### What LaPad does to protect you

- Every code works once, and every connection needs a yes on the laptop.
- Only one device can be connected at a time.
- After 5 wrong codes it makes a new one, and after 15 it stops taking connections.
- Other websites can't connect to it.
- It disconnects after 30 minutes without a touch.
- The iPad can type text and press a short list of keys, but not the Windows key, Alt, or shortcuts other than Undo.

## What is tested

| Feature | Status |
| --- | --- |
| Seeing the laptop and drawing with the Pencil on Windows | Works on a real laptop and iPad A16 |
| Pencil pressure | Works in Paint.NET 5 on the same devices |
| Second monitor on Windows | Works on the same devices, with Virtual Display Driver |
| Line smoothing, new in 1.5 | Still being tested |
| Fingers, the button bar and resting your hand | Still being tested |
| Typing from the iPad | Still being tested |
| Mac | Not tested yet |
| Sound | Not in this version |

Tried it on something else? [Open an issue](https://github.com/SaneRoad-riri/lapad/issues) and say which laptop and iPad you have, and what worked or broke.

## How it works

The laptop runs a small Python server. It takes pictures of the screen, packs them as JPEGs and sends them to the iPad over a WebSocket. The iPad page draws them and sends back every point the Pencil passed through, with its pressure and tilt.

- **Pressure:** LaPad makes a synthetic Windows pen, so drawing apps treat the Pencil like a real one.
- **Smooth lines:** each stroke is filtered and turned into curves, because Safari sends only about 60 points a second here.
- **Low delay:** only a couple of pictures are on the way at once, and a still screen sends nothing.

| File | What it is |
| --- | --- |
| `lapad.py` | The server, screen pictures, and mouse, pen and keyboard input |
| `ipad.html` | The page the iPad opens, in plain HTML, CSS and JavaScript |
| `window.py` | The Windows app, made with CustomTkinter |
| `tools/` | Builds the Windows installer |

## License

[MIT](LICENSE)

<sub>The pictures above are LaPad's real screens from a test run on a computer, placed in drawn devices. They are not photos of an iPad.</sub>
