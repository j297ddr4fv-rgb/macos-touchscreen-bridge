# Setting up the XPS touch return path

[Project overview](../README.md) · [中文说明](README.md) · [Validation](Evidence/public-build.md)

All paths below start in the repository’s `XPS` directory unless specified. The bridge adds touch to an **existing** extended desktop stream. It does not create a virtual display, pair Sunshine and Moonlight, install SSH keys or change macOS security settings.

## 1. Check the reference setup

| Component | What the code expects |
| --- | --- |
| Mac | Apple silicon, macOS 27, Xcode with the macOS 27 SDK, system Python 3.9 or later |
| Secondary screen | Unique name `XPS-HEVC-60`, active, extended, 1440 × 900 points at 2×, neither mirrored nor primary |
| Linux | Ubuntu 24.04.4, GNOME Shell 46, Python 3.9+ with PyGObject, GNOME session bus |
| Input | One internal ELAN900C direct digitizer with I²C vendor/product 04F3:4216 and 10 slots |
| Video | A native Moonlight client streaming the Mac's `Desktop` at 2880 × 1800 fullscreen. No cropping, letterboxing or rotation |
| Network | Direct IPv4 route over Thunderbolt, SSH config alias with an already verified host key and a noninteractive login |

The desktop user must be able to use the GNOME session bus. The SSH account needs read access to **only the target input device**. Prefer a device-specific permission for the desktop user. The reader can also start with administrative access in a managed setup. It then drops privileges before querying the desktop or reading contacts. Do not grant blanket access to input devices for this experiment.

The Mac helper uses `sudo -n` to create the virtual USB controller. Review the source and use a trusted checkout on a development system. Never grant a persistent passwordless rule to a user-writable executable. The reference Mac had SIP disabled before testing. Compatibility with normal SIP settings remains unverified.

## 2. Build and test on the Mac

```sh
./Mac/build.sh
./Mac/pad.sh
/usr/bin/python3 -B -m unittest discover -v -s Tests
```

No live input or SSH connection is needed for these checks. The optional probe window is built by `pad.sh`. Keep both `build/` and `run/` local.

## 3. Verify the stream and install the focus helper on Linux

The GNOME helper exposes one read-only method on the desktop user's session bus. It returns an empty object outside normal, unlocked, fullscreen Moonlight use. Its [source](Linux/gnome/extension.js) and [D-Bus reply](Linux/gnome/focus.js) are small enough to review before enabling it.

On the laptop, from a copy of `XPS/`, test it on a separate bus and package it with the GNOME extension CLI. Use the desktop account.

```sh
GIO_USE_VFS=local dbus-run-session -- gjs -m Tests/gnome_focus.js
(cd Linux/gnome && gnome-extensions pack --extra-source=focus.js .)
gnome-extensions install Linux/gnome/xps-touch-focus@j297ddr4fv-rgb.github.io.shell-extension.zip
```

When GNOME has discovered the extension, enable it. GNOME may need a fresh desktop login. Save your work before signing out.

```sh
gnome-extensions enable xps-touch-focus@j297ddr4fv-rgb.github.io
```

For the focus check to pass, the Moonlight process must belong to the desktop user. Its executable must resolve to the configured absolute path, its window class must be `com.moonlight_stream.Moonlight`, and its command line must begin with the equivalent of the following. Additional options may follow. Use your own Mac stream address.

```sh
/usr/bin/moonlight stream 192.0.2.2 Desktop --resolution 2880x1800 --display-mode fullscreen
```

To diagnose focus, run this from an SSH shell **as the desktop user** with the session bus available, while Moonlight remains in the foreground.

```sh
gdbus call --session --dest org.gnome.Shell \
  --object-path /org/gnome/Shell/Extensions/XPSTouch \
  --method org.gnome.Shell.Extensions.XPSTouch.GetFocus
```

Expect a JSON string with `wm_class`, `pid`, `window_id` and `fullscreen`. A blank object, a locked session, an unknown executable or either query timing out prevents acquisition. A working focus response alone does not authorize the stream.

## 4. Configure the Mac

Copy the [example](profile.example.json) outside the checkout. Keep existing settings when upgrading.

```sh
mkdir -p "$HOME/.config/xps-touch"
cp -n profile.example.json "$HOME/.config/xps-touch/profile.json"
```

Edit the copy. The sample uses documentation-only IP addresses.

| Field | Value to supply |
| --- | --- |
| `ssh_host` | A single alias in your SSH config, without a username, options or a password |
| `linux_address` | Laptop's Thunderbolt IPv4 address. The bridge pins SSH to this address |
| `stream_address` | Mac's Thunderbolt IPv4 address, exactly as passed to Moonlight |
| `interface` | Mac route interface. Check with `/sbin/route -n get <linux_address>` |
| `desktop_user` | Unprivileged GNOME desktop account on Linux |
| `moonlight_executable` | Canonical Linux path from `readlink /proc/<pid>/exe` for the streaming process |

Use `XPS_TOUCH_CONFIG` to select another **absolute** profile path. SSH stays in batch mode with strict host checking. The local profile contains no key material. Only the desktop account, the streaming address and the expected executable are sent as settings alongside the Linux script over SSH.

## 5. Verify in stages

Run one step at a time on the Mac. Stop if any check fails. Do not run a second live bridge or attach another digitizer during a session.

```sh
/usr/bin/python3 -IB bridge.py check-config
/usr/bin/python3 -IB bridge.py simulate --seconds 10
/usr/bin/python3 -IB bridge.py probe
```

1. `check-config` validates the file locally. It leaves the network alone.
2. `simulate` sends synthetic frames from Linux to the Mac packer. No evdev device is opened and no HID device is created.
3. `probe` opens the panel read-only without grabbing it. Verify screen geometry, `focused: true` and `contacts: 0`. If it cannot open the panel, resolve access for this device only. If the screen name or geometry differs, stop and review the mapping.

**The next command sends real touch input.** Put a disposable test window on the XPS display, lift all fingers and keep sensitive actions off screen. The Mac needs authorization for the helper before launch. This foreground trial ends after about ten seconds or upon focus loss. Press Control-C in the launching terminal to end it early.

```sh
/usr/bin/python3 -IB bridge.py live --seconds 10
```

A successful attachment prints `BackBoard confirmed`. The helper matches the HID service to the intended display before forwarding contacts. The USB controller exists for the lifetime of the helper.

### Checking the display binding

An older build could report `No verified XPS attachment` when the live WindowServer record was missing from recent log history. The current bridge opens a short, filtered log subscription before USB enumeration and closes it before forwarding touches. It checks recent history if the live record is unavailable.

Look for `BackBoard confirmed (live)` or `BackBoard confirmed (history)` in the foreground output or the local `run/last.log` for a managed session. Both paths require a matching USB sender, display UUID and HID service. If both fail, check the screen mode, access to WindowServer logs and any other attached digitizer. Keep the checks enabled. Omit device IDs and raw logs from public issue reports.

## 6. Run and stop independently of the video stream

For ongoing use, the background worker must have noninteractive access to the helper. A terminal-only sudo timestamp may be unavailable to a detached session. For a temporary foreground trial, use the bounded command above instead.

```sh
/usr/bin/python3 -IB session.py on
/usr/bin/python3 -IB session.py status
/usr/bin/python3 -IB session.py off
```

Use the same checkout throughout a session. Do not delete the checkout or rebuild its helper until `off` completes. The supervisor releases the panel on focus loss and checks for the original stream and lifted fingers before resuming. Run `off` to cancel that waiting state. Holding Control and Option for around 1.2 s is an additional emergency stop in the helper, still unverified on a physical keyboard.

On Chromium-based desktop apps, a stationary press can leave input stuck. Stop touching the panel and avoid repeated clicks. A late click may arrive as the window loses focus. Stopping the bridge prevents new input from it but may not restore that window. [Details and controlled results](Evidence/public-build.md#chromium).

To remove the GNOME extension after stopping the bridge, use the desktop account on Linux.

```sh
gnome-extensions disable xps-touch-focus@j297ddr4fv-rgb.github.io
gnome-extensions uninstall xps-touch-focus@j297ddr4fv-rgb.github.io
```

## Optional launcher integration

[Integration/ms](Integration/ms) is an adapter for an existing MacExtendedDisplay launcher. Its external `display-control` program and the video stack are outside this repository. The [installer](Integration/install.py) verifies ownership and the known launcher contents before backup or replacement. Skip it for a standalone checkout. Keep site-specific video configuration and credentials outside version control.
