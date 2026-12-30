# Reproduction notes

## 31 December 2026 · Display binding

Both Mac targets built from this standalone tree and the [offline suite](tests-2026-12-31.txt) passed 79 tests. The [11 new tests](../Tests/test_attachment.py) use simulated records and pipes to cover live verification, partial reads, missing history, fallback and rejection of ambiguous or mismatched devices.

On the reference machine, the same attachment logic confirmed seven successive USB attachments using live records. The installed bridge then received physical input with up to two simultaneous contacts. The public version uses a configurable profile and omits device identifiers from its confirmation line. We kept the installed session running during the public build and did not repeat the physical trial with a fresh public installation.

## 20 December 2026 · Initial validation

Apple silicon · macOS 27.0 (26A425) · Xcode 27.2 · Ubuntu 24.04.4 · GNOME Shell 46

## What ran against the public source

| Check | Outcome |
| --- | --- |
| Mac helper and gesture probe | Both compiled for arm64. The helper passed its local signature check. |
| [Python, HID packer, Swift and session tests](tests.txt) | 68 tests passed, including 20,000 single-contact cycles and a temporary-home launcher install and restore. |
| [GNOME focus service](../Tests/gnome_focus.js) | Six rejected window states, one valid fullscreen response, then confirmed object removal. Used GJS 1.80.2 and a separate D-Bus session with synthetic window objects. |
| [Thunderbolt replay](public-replay.json) | 1,200 synthetic snapshots at a nominal 120 Hz, 1,203 reports and up to 10 simultaneous contacts. Additional releases and empty reports account for the count difference. The receiver used memory-only packing. |

The public tree replaces local addresses, the Linux account and executable path with a [per-machine profile](../profile.example.json) and supplies a narrow [GNOME helper](../Linux/gnome/). We checked its Shell entry point for syntax and the service on an isolated bus. We did not load it into the live desktop or repeat the full physical session after packaging. The real-device numbers below belong to the original reference setup with its existing focus service.

## Evidence from the reference setup

- [Physical trial and replay counters](results.json). One earlier hover implementation left stale paths even with balanced down/up counts. The revised reports clear both tip and range on lift. On the physical panel, 32 touches ended with 32 releases, zero soft cancels and zero hover paths over 90 seconds. The operator also checked mouse interaction during this run.
- [AppKit observations](appkit.txt). The click, pan and magnification delegates received direct touches. One physical contact can be visible to multiple recognizers. Gesture callback counts alone cannot establish the number of fingers.
- [Latency](timing.json) and [grid](grid.csv). The measured first-contact estimate ends at Mac receipt. The 4.78 ms estimate for the full AppKit leg was for an experimental USB scheduling variant. It was not selected for deployment.
- [Axis math](accuracy.json). Exhaustive numerical mapping error is distinct from physical accuracy, calibration, finger width and touchscreen noise.
- [Focus recovery](recovery.txt) and [input filter interlock](computer-use.txt). A focus change can happen before the first frame. Loss of focus or a held finger is retryable. A corrupted frame ends the session. The interlock is a heuristic and cannot prevent all application issues.

## Chromium

A stationary press on a disposable local web page reproduced a missing mouse-up in Chrome 159. A same-version comparison used Chrome for Testing 162.0.8228.0, clean profiles, the same fixed HID input plan and only the [MacDirectTouchEvents feature](https://github.com/chromium/chromium/commit/48c642f1488f39ac4013132b2f8823d3f9c62bdf) toggled. [Apple TN3212](https://developer.apple.com/documentation/technotes/tn3212-adopting-gesture-recognizers-for-sidecar-touch-support) describes AppKit's handling of third-party UI frameworks.

| Feature in Chrome 162 | System contact pairs | Events in the focused web content |
| --- | ---: | --- |
| Disabled | 11 | After two clicks, the third press produced a down with no timely up. Eight later contacts produced no page input. A click arrived at teardown, 6,967 ms after the down. |
| Enabled | 11 | 11 touch starts, 11 touch ends, nine clicks, a drag with pointer cancellation, and a long-press context menu event. |

[Per-contact results](chromium-touch.json) separate events before and after blur. This comparison identifies a working Chromium path for web content. The fault boundary between AppKit and individual applications is still uncertain. Reattaching the USB helper failed to restore the affected content view. Focus-switch recovery was inconclusive. No synthetic touches were sent to a personal browser profile or chat window.

## Repeating the checks

Use the [setup guide](../SETUP.md) for build, offline tests and the SSH replay. Live window tests in [Tests](../Tests/) are separate and can take focus. Review the target, stop any active touch session and clear the test display before opting into those tests. Do not post raw logs, display UUIDs, real coordinates, SSH config, or credentials in public reports.
