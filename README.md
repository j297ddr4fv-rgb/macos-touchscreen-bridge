# macOS Touchscreen Bridge

[![Bridge license MITNC-1.0](https://img.shields.io/badge/Bridge-MITNC--1.0-b42318.svg)](LICENSES/LicenseRef-MITNC-1.0.txt) [![Upstream license MIT](https://img.shields.io/badge/Upstream-MIT-2463a6.svg)](LICENSES/MIT.txt)

[中文实践与安装](XPS/README.md) · [Setup](XPS/SETUP.md) · [Porting guide](XPS/PORTING.md) · [Measurements](XPS/Evidence/) · [Original research](UPSTREAM.md)

**我们手里已有一台带触摸屏的 Linux 笔电。** 先把 Mac 的扩展桌面串流到笔电，再把手指在这块内置屏上的动作传回 Mac。Mac 上的 AppKit 测试窗口实际收到了直接触摸，可以轻点、拖动和双指缩放。这个方案需要笔电继续运行 Linux，实测范围限于下方的硬件和显示模式。

**Start with a laptop that already has a touchscreen.** A Dell XPS runs Linux and displays a Mac mini's extended desktop in fullscreen Moonlight. The laptop still owns its built-in digitizer. This bridge sends those contacts back to the Mac, where AppKit can receive them as [direct touches](https://developer.apple.com/documentation/appkit/nstouch/touchtype/direct) on the streamed display.

A standalone USB monitor presents a digitizer directly to the Mac. Here, video and touch travel in opposite directions over a Thunderbolt network link. This gives us control over how the Mac-side touch device is created and associated with the display.

```mermaid
flowchart TB
    subgraph Mac["Mac mini · macOS 27"]
      Screen["Virtual display · 1440 × 900 pt at 2×"]
      HID["Virtual USB touchscreen"]
      View["AppKit view on the virtual display"]
      HID -->|"displayUUID binding"| View
    end
    subgraph Dell["Dell XPS 13 · Linux"]
      Client["Moonlight · 2880 × 1800"]
      Panel["Built-in ELAN touchscreen"]
    end
    Screen -->|"Sunshine video"| Client
    Panel -->|"evdev snapshots over SSH"| HID
```

## Startup fix · 31 December 2026

A correctly attached screen could fail to start when macOS omitted the attachment from recent log history. The bridge now subscribes to the matching WindowServer event before creating the USB device. It still verifies the sender and display before forwarding a single touch. [How to check the result](XPS/SETUP.md#checking-the-display-binding) · [Regression tests](XPS/Tests/test_attachment.py)

## What other projects can reuse

[Draco Glasser's investigation](https://github.com/glasses666/macos27-external-touch) identified the missing `displayUUID` association on a physical USB digitizer. This standalone project keeps the physical hardware on Linux and creates a dedicated virtual USB device on the Mac. It continues the [original XPS implementation](https://github.com/j297ddr4fv-rgb/macos27-external-touch/tree/304865b104434457f4fe0db8aec20791828801c6) with its full Git history.

| Question | Implementation |
| --- | --- |
| Which screen owns this finger? | [Binding](XPS/Mac/Bind.hpp) supplies the target UUID early in USB enumeration. [The bridge](XPS/bridge.py) checks the matching BackBoard sender and display before forwarding input. A capability flag alone proved ambiguous. |
| How does a finger end? | [HID reports](XPS/Mac/Reports.hpp) clear tip and range together, release old contacts before slot reuse and finish with an empty report. |
| Which coordinate space applies? | [Linux normalization](XPS/Linux/touch.py) and [the Swift decoder](XPS/SDK/README.md) separate panel units, USB units and AppKit points. The 2× correction belongs to this particular setup. |
| Who should get input when the user switches apps? | [The session controller](XPS/session.py) pauses forwarding when the client loses focus, waits for the same stream and requires all fingers to lift before resuming. |

## What we tested

The reference setup used macOS 27.0 (26A425) on Apple silicon, Ubuntu 24.04.4 with GNOME 46 on a Dell XPS 13 9340, an ELAN900C panel (04F3:4216) and a non-mirrored secondary display named `XPS-HEVC-60`.

| Test | Result | Scope |
| --- | --- | --- |
| [Physical panel](XPS/Evidence/results.json) | 32 downs, 32 ups, 988 of 988 reports completed in 90 s | One finger at a time |
| [AppKit gesture test](XPS/Evidence/appkit.txt) | Direct touch, tap, pan and pinch | Controlled contacts in a dedicated window |
| [Timing](XPS/Evidence/timing.json) | First contact 2.42 ms median, 3.01 ms p95 | Synthetic Linux processing to Mac receipt. Excludes scanning, rendering and video |
| [Coordinate grid](XPS/Evidence/grid.csv) | 100 of 100 target positions matched | Two builds, 50 synthetic points per build |
| [Public source checks](XPS/Evidence/public-build.md) | 79 Mac tests passed on 31 December. Earlier checks covered the GNOME service on a private bus and a 10-contact SSH replay. | No live input during packaging |

> [!WARNING]
> **Experimental, with a known stuck-input case.** On this macOS build, a stationary press around 180 ms left Chromium 159 web content waiting for a mouse-up. Further clicks may fail, and a delayed click can occur on blur. Avoid sensitive controls. [Paired Chromium 162 tests](XPS/Evidence/chromium-touch.json) completed 11 of 11 touch sequences with native touch enabled. This does not establish a fix in older desktop apps.

## Try the offline checks first

From the repository root on an Apple silicon Mac with the macOS 27 SDK, run the following. These commands build locally and run isolated tests. They leave the desktop, network, live touch device and any installed launcher alone.

```sh
git clone https://github.com/j297ddr4fv-rgb/macos-touchscreen-bridge.git
cd macos-touchscreen-bridge/XPS
./Mac/build.sh
./Mac/pad.sh
/usr/bin/python3 -B -m unittest discover -v -s Tests
```

The [setup guide](XPS/SETUP.md) covers the existing video stream, Linux focus helper, per-machine configuration, a bounded trial and how to stop. The project implements the touch return path. Bring your own virtual display and Sunshine/Moonlight stream. Other panels, mirroring and other scale factors need separate validation.

The live helper needs administrative privileges and relies on system behavior that may change between macOS builds. The reference Mac already had SIP disabled. We have no result with SIP enabled. No security settings are changed by the build or tests.

## Credits and license

[License by file](LICENSE) · [MITNC-1.0 terms](LICENSES/LicenseRef-MITNC-1.0.txt) · [Original MIT notice](LICENSES/MIT.txt)

The bridge and this README are distributed under **MIT + NO CLAUDE 1.0** for the project author's contributions. Section 2 excludes Anthropic and specified related parties. Independent users may choose their own tools for their own purposes under Section 2(c). Redistributors must carry the applicable notices and restrictions forward.

Draco Glasser’s research remains under **MIT**. The change preserves earlier MIT grants, including the [previous snapshot](https://github.com/j297ddr4fv-rgb/macos-touchscreen-bridge/tree/052a7ddb557d397bea5296ccddab500b5de459ad).

- Original investigation and MIT license © 2026 Draco Glasser. The [original README](UPSTREAM.md), [evidence](EVIDENCE.md) and [outreach notes](OUTREACH.md) are preserved here.
- XPS touch bridge, tests and documentation developed with **[GPT-6.3 Astra](https://openai.com/index/introducing-gpt-6-3-astra/)** through Codex. The project owner supplied the hardware, tested the touchscreen and reported the application failures.
- [Related projects and technical references](XPS/README.md#参考)
