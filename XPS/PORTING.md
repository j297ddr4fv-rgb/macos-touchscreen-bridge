# Adapting the laptop approach

The reusable idea is to separate the machine that owns the physical sensor from the one that owns the desktop. A second-screen project can keep its video implementation and transport the touch state independently. This checklist describes what would have to change on new hardware. Only the reference XPS combination has been tested.

## Start at the seam that matches your project

| If you already have… | Start with… | Check before trying it live |
| --- | --- | --- |
| A streamed desktop on another touchscreen laptop | [Linux contact reconstruction](Linux/touch.py) | Device identity, direct-touch property, slot count, physical orientation, panel range and safe access to one device |
| A complete set of contact IDs and coordinates from another client | [Frame and USB formats](Mac/Reports.hpp) | Generate offline snapshots first. Test partial lifts, immediate ID reuse, cancellation and loss of transport |
| An independently enumerated virtual USB touchscreen on a Mac | [Early display association](Mac/Bind.hpp) and [verification](bridge.py) | Confirm the intended service, sender and display UUID. Check a dedicated AppKit view before general use |
| A native macOS app or instrument | [AppKit probe](Mac/Pad.m) and [raw HID SDK](SDK/README.md) | Prefer AppKit view coordinates. Only a raw report reader needs the inverse HID scale |

## Trace a single finger

1. **Choose the destination.** Resolve a unique, active secondary screen when binding. Display IDs can change after a reconnect. A global capability bit may be true on multiple screens. Reject an ambiguous target and tear down on reconfiguration.
2. **Rebuild complete state.** Linux can omit unchanged axes, including on a new tracking ID. Accumulate slot updates through `SYN_REPORT`. If the kernel reports `SYN_DROPPED`, end the session. A stale finger can block other input.
3. **Define one mapping.** The reference stream fills the whole panel. A cropped, rotated or letterboxed client must first map the visible video rectangle to the remote content. Reject touches outside it. Recheck corners, center, seams between displays and the last row and column after a scale change.
4. **End contacts explicitly.** Handle slot reuse as an end followed by a begin. Verify tip, in-range state and any remaining active paths, including after a link loss. A count of equal downs and ups can hide hover paths.
5. **Separate system acceptance from application delivery.** Match the new USB sender to the intended screen, observe direct gestures in a disposable window, then verify the target application. A browser can still translate touches into mouse events.

## Wire format used in this fork

Every SSH snapshot is 128 bytes, little-endian. It starts with four ASCII bytes `XT01` and a 32-bit sequence number starting at zero. Ten 12-byte slots follow. Each contains a signed 32-bit tracking ID (`-1` means up) and four unsigned 16-bit values for X, Y, width and height. Values must be within 0–32767. The Mac validates and converts this snapshot to the separate [102-byte USB report](SDK/mapping.json).

Keep a fixture for each new panel. Validate the packed report in memory, measure timing at named boundaries and then test a dedicated window. Collect aggregate counts rather than private touch traces. If you have a physical USB monitor directly connected to the Mac, the [upstream evidence](../EVIDENCE.md) describes a different enumeration path. This project has not verified a fix for that path.
