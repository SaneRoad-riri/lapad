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

LaPad shows your laptop's screen on your iPad, phone or Android tablet and lets you draw, click, scroll and type on it. It opens in the browser, so there is no app to install there.

- **Draw** in your laptop's own apps with Apple Pencil or another pen, with pressure on Windows
- **Type** on the laptop from the iPad's or phone's keyboard
- **Use your phone** as a board of big buttons, or hold it sideways to play with both thumbs
- **Hear the laptop** on your device, from Windows
- **See how well it's connected** on the Activity page, with a live graph, technical details and a history
- **Go live safely** with a livestream mode that hides the code and what you type
- **Add a second screen** by using the iPad as an extra monitor on Windows
- **Connect** by scanning a code, then clicking Allow on the laptop
- **Make it yours** with eight themes, even one with a cat, for the laptop window and your device

> [!WARNING]
> **Whoever is connected can see and control your laptop.** The connection is encrypted unless you turn that off. Use it on home Wi-Fi only, and read [Safety](#safety) first.

**This is an early beta.** It has been tried on one Windows laptop and one iPad (A16). See [what is tested](#what-is-tested).

## Install

### Windows

1. Install [Python 3.10 or newer](https://www.python.org/downloads/) and tick **Add python.exe to PATH**.
2. Download the LaPad zip from [Releases](https://github.com/SaneRoad-riri/lapad/releases), right-click it and choose **Extract All**.
3. Double-click `install-windows.bat`. The first setup needs internet and can take a few minutes.

LaPad is now on your desktop and in the Start menu. The files aren't signed, so Windows may show a warning. If the firewall asks, allow **Private networks** only.

The first time, a short welcome helps you pick a look and connect. You can see it again under **Help**. LaPad's window needs Microsoft Edge WebView2, which comes with Windows 11 and most Windows 10 laptops. If yours doesn't have it, `LaPad-Setup.exe` gets it from Microsoft, and the zip version tells you where to download it.

LaPad says so on its Dashboard when a new version is out. If you installed it with `LaPad-Setup.exe`, click **Update**, and LaPad closes, updates and opens again. If you used the zip, run `install-windows.bat` from the new version. To remove LaPad, delete its icons and the folders `%LOCALAPPDATA%\LaPad` and `%APPDATA%\LaPad`, which has your settings and remembered devices.

### Mac (not tested yet)

1. Install [Python 3.10 or newer](https://www.python.org/downloads/), then download and unzip LaPad.
2. Open Terminal, type `bash ` (with a space), drag in `start-mac.command` and press Enter.
3. Under System Settings > Privacy & Security, allow Terminal in both **Screen Recording** and **Accessibility**, then start it again.

## Connect

<img src="docs/window.png" width="560" alt="The LaPad window on the laptop, with a QR code to scan, a six-digit code and quick switches">

1. Put your iPad, phone or tablet on the same Wi-Fi and open LaPad on the laptop. It needs internet, and an iPad or iPhone needs version 26.4 or newer.
2. Scan the code with its camera.
3. On the laptop, click **Allow**. In the Terminal version, type `y` and press Enter.

**Switched tabs or apps?** Go back to LaPad on the iPad and it connects again by itself, for up to 30 minutes. If LaPad says **Not encrypted**, you also click **Allow** on the laptop again. After that, or once you close LaPad or click **Disconnect** on the laptop, use the new code. If LaPad is still open on the iPad, you can type the six digits there instead of scanning.

**Your own device?** Click **Allow and remember this device** instead of **Allow**. From then on, open LaPad on your laptop, then on the device, and it connects without a code or a click, also on other days. This works only while the connection is encrypted, by LaPad or by Tailscale.

- Open LaPad from its Home Screen icon and remember it there. Safari and the icon count as two devices, and Safari may forget websites you haven't used for a week.
- **Devices** in the LaPad window lists what it remembers, with a **Forget** button. A device that isn't used for 30 days is forgotten too.
- After **Disconnect** on the laptop, LaPad asks you before that device can come back.
- A device remembers one laptop, the last one that chose to remember it.
- If it can't find your laptop on another Wi-Fi, scan the code once. You don't need to click Allow.

**Older iPad, or no internet?** Turn off **Encryption** on LaPad's Dashboard, and read [Safety](#safety) first. You can then also type the address into Safari.

**On Android,** Chrome asks if the page may reach devices on your network. Tap **Allow**, because that is how it finds your laptop. If you tapped Block, change it in the browser's settings for this page.

**To hide the browser's bars** on an iPad or iPhone, tap **Share**, then **Add to Home Screen**, and open LaPad from its icon. Tap **Scan the code on your laptop** there and allow the camera. On Android, tap the full screen button next to the arrow that hides the buttons.

## Use it

| On the iPad | What it does |
| --- | --- |
| **Pencil** | Press to click, drag to draw. Once you use it, resting your hand does nothing. |
| **Fingers** | Turn off **Pencil only**. One finger clicks, two fingers scroll. |
| **Zoom** | Spread two fingers to zoom in, also with **Pencil only** on. Drag two fingers to move around. Tap **Full picture** to go back. |
| **Right click** | Tap the button, then tap the screen. |
| **Drawing** and **Games** | Switch between your two sets of buttons. A button for one key, such as W or Shift, stays pressed while you hold it. |
| **Keyboard** | Tap where the text should go, then tap the button and type. Dictation, paste and handwriting with the Pencil work in the text box too. |
| **Next screen** | Shows up if the laptop has more than one screen. |
| **Arrow at the end of the bar** | Hides the buttons. Tap it again to bring them back. |
| **Smooth, A bit slow, Slow** | How quickly the laptop answers right now. With more than one screen, it is only a green, yellow or red dot. |

### On a phone

Held upright, the picture is at the top and the buttons are below it, with their names. Held sideways, the buttons are left and right of the picture, under your thumbs. W, A, S, D and the arrows stand as on a keyboard, if the set has all four.

The phone uses the same buttons that you choose for the iPad. Spread two fingers to zoom in before you tap something small.

### Choose your own buttons

Open **Buttons** in the LaPad window on the laptop. Each set holds up to 12 buttons. Click a ready-made one to add it, or **Make my own** and press the keys you want. Changes show up on your device right away.

The drawing buttons use the shortcuts of Paint.NET. Other apps may use different keys for some of them, such as the brush size.

### Themes and left-handed layout

Pick a theme under **Appearance**. Your device changes with it, also while it is connected. It stays dark there, so that the picture of your laptop stands out.

Draw with your left hand? Under **Drawing**, set **The hand you draw with** to **Left**. The bar on an iPad or tablet is then mirrored, so your hand doesn't cover the buttons you use most. Phones stay as they are.

### Hear the laptop (Windows)

Tap the speaker button next to **Hide the buttons**, and your device plays what the laptop plays. Tap it again to stop. It's off until you tap it.

- **Hearing it twice?** Turn on **Only on your device** on LaPad's Dashboard. The laptop is then muted while your device plays, and gets its sound back when you stop, disconnect or close LaPad. If your laptop can't do that, LaPad notices and lets both play.
- **Volume:** use your device's own volume buttons. The laptop's volume doesn't change what your device plays. This needs Windows 10 version 2004 or newer.
- **Wireless headphones** on the iPad or phone add their own delay. For games, use the speakers or a cable.
- **Some movie apps** protect their sound, so it can stay silent.

LaPad only sends what the laptop plays. It doesn't use the microphone and doesn't record anything.

### Activity (Windows)

**Activity** tells you if your device keeps up: **Smooth**, **A bit slow** or **Slow**, with a graph of the last minute. Click **Details** for the delay, pictures per second, picture data and more. **Copy a report** copies the numbers as text, which helps when you report a problem.

The history shows when devices were connected and how well it went. It stays on your laptop for 30 days, and you can clear it any time. It never holds what you draw, type or see.

### Livestream mode (Windows)

Turn on **Livestream mode** under **Livestream** before you go live. It hides the LaPad window, the code and what you type on the iPad from your viewers.

- **Streaming with OBS on the laptop?** Click **Copy link**, add a **Browser** source in OBS, paste the link, and set it to 1920 by 1080. Don't use Display Capture, because that shows your typing. The link works only on this laptop. Keep it to yourself.
- **Streaming the iPad itself?** Choose **The iPad itself**. The picture on the iPad is covered while you type, so look at the laptop.
- **Cover** on the iPad, or **Cover the stream** on the laptop, hides everything until you show it again.
- While it's on, the LaPad window is also gone from the picture on your iPad. It's still open on the laptop.

**It can't hide** other apps, messages and notifications, typing on the laptop's own keyboard, or words that are still on the screen after you close the iPad's keyboard. Try it in a recording first.

### Pencil pressure (Windows)

On LaPad's **Drawing** page, choose what the Pencil works as:

- **Mouse** for games and simple apps. This is the default.
- **Pen with pressure** for drawing apps. Pick a brush that supports pressure, such as the Paintbrush in Paint.NET 5.
- **Extra steady pen** to smooth shaky lines more. The line trails the Pencil a little.

### If it's slow

Turn on **Faster picture** in LaPad and stay close to your Wi-Fi router.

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
| `--plain` | Doesn't encrypt, for an older iPad or iPhone, or without internet |
| `--ip 100.x.y.z` | Uses this address, for example the one from Tailscale |

`tools\build-windows.bat` makes a version for laptops without Python. With [Inno Setup 6](https://jrsoftware.org/isdl.php) on your PATH, it makes an installer too. That version isn't signed, so Windows warns about it.

</details>

## Safety

Whoever is connected can see the laptop, control it, and type on it.

- Use it on home Wi-Fi with a good password, **never on school or cafe Wi-Fi**.
- **If LaPad says Not encrypted, don't open or type passwords or banking.** Someone on the same Wi-Fi with the right tools could watch the connection or tamper with it, including what you type.
- Only allow a connection when you are the one connecting right now.
- Close LaPad on the laptop when you're done. In the Terminal version, press Ctrl+C.
- Buttons on the iPad can press only the shortcuts you chose on the laptop, and never the Windows key or Alt.
- Never open its port on your router.

### How the encryption works

The iPad opens LaPad's page from GitHub over https. That page connects straight to your laptop with [WebTransport](https://developer.mozilla.org/docs/Web/API/WebTransport_API), which uses TLS 1.3. The laptop makes a new certificate each time LaPad starts, or once a week if it remembers a device. The QR code holds its fingerprint, and the iPad accepts no other. Your screen and what you type never go through GitHub.

- **It protects against** someone on your Wi-Fi reading the connection, changing it, or pretending to be your laptop.
- **It doesn't protect against** someone who is let in with Allow, someone who takes a picture of the code and is let in, or bad software on the laptop or iPad. People on the Wi-Fi can still see that the two devices are connected and how much they send.
- **You trust** GitHub and this project, because the page comes from there.

This part is new and has not been checked by a security expert.

### Or use Tailscale

LaPad uses [Tailscale](https://tailscale.com) by itself if the laptop has it. Everything between the two devices is then encrypted too, it works on older iPads, and it's free for personal use.

1. Install [Tailscale](https://tailscale.com/download) on the laptop and the iPad, and sign in to the same account on both.
2. Start LaPad. It should say **Encrypted with Tailscale**.
3. If it says it's not encrypted, copy the laptop's address from the Tailscale app (it starts with 100.) and run `start-windows.bat --ip` with that address.

### What LaPad does to protect you

- Every code works once, and every new device needs a yes on the laptop.
- A device is remembered only if you choose it. It gets a secret of its own, which it sends only over the encrypted connection. The laptop keeps only a fingerprint (a hash) of that secret, in a file that Windows encrypts for your account. **Anyone who can unlock a remembered device can use your laptop while LaPad is open,** so remember only your own, and forget it under **Devices** if you lose it.
- Without encryption, no device is remembered, because someone on the Wi-Fi could copy the secret.
- An iPad you allowed can come back without asking for 30 minutes after it leaves, only in the same tab and only while encrypted. **Disconnect** on the laptop ends that at once.
- Only one device can be connected at a time.
- After 5 wrong codes it makes a new one, and after 15 it stops taking connections.
- Other websites can't connect to it.
- To tell you about new versions, it asks GitHub for the list of releases when it opens and twice a day. GitHub sees your internet address, as with any website. You can turn this off under **Appearance**.
- It downloads an update only after you click **Update**, and only from this repository. It installs the file only if its SHA-256 fingerprint is the one GitHub lists for it, so a damaged or swapped download never runs. **It can't protect you if someone gets into the GitHub account that publishes LaPad,** because they could publish a bad version there. The installer isn't signed, so Windows can't check who made it either.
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
| Phones and Android, new in 1.9 | Works in Chrome with simulated phones. Not tried on a real phone or Android tablet yet |
| Encryption, new in 1.7 | Works in Chrome with a simulated Windows. Not tried on a real laptop and iPad yet |
| Connecting again by itself, new in 1.8 | Works in Chrome. Not tried on a real iPad yet |
| Themes, left-handed layout and the update notice, new in 1.8 | Works in Chrome with a simulated laptop. Not tried on a real laptop and iPad yet |
| Remembering a device, new in 1.9 | Works in Chrome with a simulated laptop. Not tried on a real laptop and iPad yet |
| Updating from inside LaPad, new in 2.0 | Works with the real installer in a simulated Windows. Not tried on a real laptop yet |
| The new animated window, new in 2.0 | Opens on a real laptop. How smooth it feels there is still being tested |
| Livestream mode, new in 2.0 | Works in Chrome with a simulated laptop. Hiding the window, OBS and a real iPad are not tried yet |
| Activity page, new in 2.0 | Works in Chrome with a simulated laptop. Not tried on a real laptop and iPad yet |
| Mac | Not tested yet |
| Sound, new in 2.0 | Works on a real laptop and device |
| Sound only on your device, new in 2.0 | Works with simulated speakers. Not tried on a real laptop yet |

Tried it on something else? [Open an issue](https://github.com/SaneRoad-riri/lapad/issues) and say which laptop and iPad you have, and what worked or broke.

## How it works

The laptop runs a small Python server. It takes pictures of the screen, packs them as JPEGs and sends them to the iPad over an encrypted connection. The iPad page draws them and sends back every point the Pencil passed through, with its pressure and tilt.

- **Pressure:** LaPad makes a synthetic Windows pen, so drawing apps treat the Pencil like a real one.
- **Smooth lines:** each stroke is filtered and turned into curves, because Safari sends only about 60 points a second here.
- **Sound:** goes out uncompressed in pieces of 10 ms. With encryption it has its own stream, so it doesn't wait behind a picture.
- **Low delay:** only a couple of pictures are on the way at once, and a still screen sends nothing.

| File | What it is |
| --- | --- |
| `lapad.py` | The server, screen pictures, and mouse, pen and keyboard input |
| `secure.py` | The encrypted connection |
| `memory.py` | The remembered devices |
| `activity.py` | How well a device keeps up, and the history |
| `update.py` | Finding, checking and installing updates |
| `ipad.html` | The page that iPads, phones and tablets open, in plain HTML, CSS and JavaScript |
| `sound.py` | Listens to what the laptop plays |
| `stream.py` | Livestream mode and the picture for OBS |
| `window.py` | The Windows app: what the window knows and does |
| `window.html` | How the window looks and moves, shown by Microsoft Edge WebView2 through [pywebview](https://pywebview.flowrl.com) |
| `tools/` | Builds the Windows installer |

## License

[MIT](LICENSE). The page's code scanner is [jsQR](https://github.com/cozmo/jsQR), under the [Apache License 2.0](art/LICENSE-jsqr.txt).

<sub>The pictures above are LaPad's real screens from a test run on a computer, placed in drawn devices. They are not photos of an iPad.</sub>
