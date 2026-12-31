# LaPad

See your laptop on your iPad and control it with Apple Pencil. No iPad app needed.

![The iPad showing a laptop screen, with a line drawn by Pencil](docs/ipad.jpg)

## Start it

You need [Python 3.10 or newer](https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH** when installing.

- **Windows:** double-click `start-windows.bat`. If Windows asks about the firewall, allow **Private networks** only.
- **Mac:** open Terminal, type `bash ` (with a space), drag in `start-mac.command`, press Enter. Then allow Terminal under System Settings > Privacy & Security, in both **Screen Recording** and **Accessibility**, and start it again.

The first start takes a minute. Then:

1. Scan the code with the iPad camera, or type the address into Safari.
2. On the laptop, type `y` and press Enter to allow the iPad.

You get a new code each time the iPad disconnects.

## Use it

- **Pencil:** press to click, drag to draw. Resting your hand does nothing once the Pencil is used.
- **Fingers:** turn off **Pencil only**. One finger clicks, two fingers scroll.
- **Right click:** tap the button, then tap the screen.
- **Next screen:** shows up if the laptop has more than one screen.

If it's slow, start it with `--width 1280 --quality 55`.

## Use the iPad as a second monitor (Windows)

LaPad shows any screen the laptop has, so give it an extra one:

1. Install the free [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver) and set the display count to 1.
2. In Settings > System > Display, choose **Extend these displays**.
3. Start LaPad and tap **Next screen** on the iPad.

On a Mac, use Sidecar, which is built in.

## Safety

Whoever is connected can see and control the laptop.

**On its own,** LaPad's connection is not encrypted. Someone on the same Wi-Fi with the right tools could watch it or tamper with it. Use it on home Wi-Fi with a good password, never on school or cafe Wi-Fi, and don't open passwords or banking while it runs.

**With Tailscale (recommended),** everything between the two devices is encrypted. It's free for personal use.

1. Install Tailscale on the laptop and the iPad, and sign in to the same account on both.
2. Start LaPad. It should say **Encrypted with Tailscale**.
3. If it says NOT ENCRYPTED, copy the laptop's address from the Tailscale app (it starts with 100.) and start LaPad with `--ip` and that address.

Always:

- Only type `y` when you are the one connecting right now.
- Press Ctrl+C on the laptop when you're done.
- Never open this port on your router.

What LaPad does: single-use codes, a yes on the laptop for every connection, one device at a time, new codes after 5 wrong tries and closing after 15, no access from other websites, and a disconnect after 30 minutes without a touch.

## Not in this version

Sound, Pencil pressure, and typing from the iPad. 

Files: `lapad.py` is the laptop side, `ipad.html` is the page the iPad opens.
