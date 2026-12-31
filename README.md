# LaPad

See your laptop on your iPad and control it with Apple Pencil. No iPad app needed.

![The iPad showing a laptop screen, with a line drawn by Pencil](docs/ipad.jpg)

## Start it

**Windows:** run `LaPad-Setup.exe`, then open LaPad from the desktop or the Start menu. You don't need Python.

- If Windows says it protected your PC, that is because the app isn't signed. Click **More info > Run anyway**.
- If Windows asks about the firewall, allow **Private networks** only.

To make `LaPad-Setup.exe` yourself, install Python and [Inno Setup 6](https://jrsoftware.org/isdl.php), then run `tools\build-windows.bat`. If `ISCC` isn't on your PATH, open `tools\lapad.iss` in Inno Setup and press Compile.

**Without the app:** you need [Python 3.10 or newer](https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH** when installing.

- **Windows:** double-click `start-windows.bat`.
- **Mac:** open Terminal, type `bash ` (with a space), drag in `start-mac.command`, press Enter. Then allow Terminal under System Settings > Privacy & Security, in both **Screen Recording** and **Accessibility**, and start it again.

Then:

1. Scan the code with the iPad camera, or type the address into Safari.
2. On the laptop, click **Allow**. Without the app, type `y` and press Enter.

You get a new code each time the iPad disconnects.

## Use it

- **Pencil:** press to click, drag to draw. Resting your hand does nothing once the Pencil is used.
- **Fingers:** turn off **Pencil only**. One finger clicks, two fingers scroll.
- **Right click:** tap the button, then tap the screen.
- **Keyboard:** tap where the text should go on the laptop, then tap the button and type. Tap it again to close. Dictation, paste, and writing in the text box with the Pencil work too.
- **Next screen:** shows up if the laptop has more than one screen.

The Windows app's **Settings** also has Dark or Light and the app color.

If it's slow, choose **Faster** in LaPad's **Settings**. Without the app, start it with `--width 1280 --quality 55`.

## Use the iPad as a second monitor (Windows)

LaPad shows any screen the laptop has, so give it an extra one:

1. Install the free [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver) and set the display count to 1.
2. In Settings > System > Display, choose **Extend these displays**.
3. Start LaPad and tap **Next screen** on the iPad.

On a Mac, use Sidecar, which is built in.

## Safety

Whoever is connected can see the laptop, control it, and type on it.

**On its own,** LaPad's connection is not encrypted. Someone on the same Wi-Fi with the right tools could watch it or tamper with it, including what you type. Use it on home Wi-Fi with a good password, never on school or cafe Wi-Fi, and don't open or type passwords or banking while it runs.

**With Tailscale (recommended),** everything between the two devices is encrypted. It's free for personal use.

1. Install Tailscale on the laptop and the iPad, and sign in to the same account on both.
2. Start LaPad. It should say **Encrypted with Tailscale**.
3. If it says NOT ENCRYPTED, copy the laptop's address from the Tailscale app (it starts with 100.) and start LaPad with `--ip` and that address (`start-windows.bat --ip 100.x.y.z`).

Always:

- Only allow a connection when you are the one connecting right now.
- Close LaPad on the laptop (Ctrl+C without the app) when you're done.
- Never open this port on your router.

What LaPad does: single-use codes, a yes on the laptop for every connection, one device at a time, new codes after 5 wrong tries and stopping after 15, no access from other websites, and a disconnect after 30 minutes without a touch. The iPad can type text and press a short list of keys, but not the Windows key, Alt, or shortcuts other than Undo.

## Not in this version

Sound and Pencil pressure.

Files: `lapad.py` is the laptop side, `window.py` is the Windows app around it, `ipad.html` is the page the iPad opens, `art` has the logo and menu pictures, and `tools` makes the installer.
