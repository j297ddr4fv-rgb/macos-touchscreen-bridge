// SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
// SPDX-License-Identifier: LicenseRef-MITNC-1.0
// Fixed-format, touch-only HID reports. The remote has no control over HID descriptors.
#pragma once
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <vector>

namespace xps {
constexpr int count = 10, top = 32767;
// HID axes occupy 1/panelDivisor of the nominal range. Direct USB
// readers should use SDK/XPSTouch.swift (ms touch sdk) to invert this once.
// AppKit NSTouch already returns points. Do not apply this factor again.
constexpr int panelDivisor = 2;
constexpr int mmX = 288, mmY = 180;
using Bytes = std::vector<uint8_t>;

// The input is a snapshot, little endian. Each slot contains the kernel tracking ID
// (-1 if up), an absolute position and contact extents in units of 1/32767 of the panel.
#pragma pack(push, 1)
struct Slot {
    int32_t tracking;
    uint16_t x, y, w, h;
};
struct Frame {
    char magic[4];
    uint32_t serial;
    Slot slot[count];
};
struct Contact {
    uint8_t state, id;
    uint16_t x, y, w, h;
};
struct Report {
    uint8_t number = 1;
    Contact finger[count] = {};
    uint8_t used = 0;
};
#pragma pack(pop)
static_assert(sizeof(Frame) == 128 && sizeof(Report) == 102);
// Verified on the 27.0 / 1440x900 @2x virtual screen. Hit testing uses
// the backing extent. Avoid sending the exact far edge of the screen.
inline void applyPanelScale(Frame &f) {
    for (auto &v : f.slot) {
        v.x = std::min((v.x + panelDivisor / 2) / panelDivisor, top / panelDivisor);
        v.y = std::min((v.y + panelDivisor / 2) / panelDivisor, top / panelDivisor);
    }
}
inline Frame blank(uint32_t seq = 0) {
    Frame f{};
    std::memcpy(f.magic, "XT01", 4);
    f.serial = seq;
    for (auto &v : f.slot)
        v.tracking = -1;
    return f;
}
inline bool valid(const Frame &f) {
    if (std::memcmp(f.magic, "XT01", 4))
        return false;
    for (int i = 0; i < count; i++) {
        auto a = f.slot[i];
        if (a.tracking < -1 || a.x > top || a.y > top || a.w > top || a.h > top)
            return false;
        if (a.tracking >= 0)
            for (int j = 0; j < i; j++)
                if (f.slot[j].tracking == a.tracking)
                    return false;
    }
    return true;
}

// HID Usage Tables, Digitizers 0x0d / Touch Screen 0x04. Parallel mode.
// A maximum-contact-count feature report is available before the first touch.
inline Bytes descriptor() {
    Bytes b{5, 13, 9, 4, 0xa1, 1, 0x85, 1};
    auto add = [&](std::initializer_list<uint8_t> v) { b.insert(b.end(), v); };
    for (int i = 0; i < count; i++) {
        add({9, 0x22, 0xa1, 2, 0x15, 0, 0x25, 1, 0x75, 1, 0x95, 1});
        for (uint8_t usage : {0x42, 0x32, 0x47})
            add({9, usage, 0x81, 2}); // Tip, In Range, Confidence
        add({0x95, 5, 0x81, 3, 0x95, 1, 0x75, 8, 9, 0x51, 0x25, 127, 0x81, 2});
        add({0x75, 16, 0x26, 255, 127, 0x35, 0, 0x55, 14, 0x65, 17, 5, 1}); // linear cm, exponent -2
        auto axis = [&](uint8_t usage, unsigned mm) {
            unsigned p = mm * 10;
            add({9, usage, 0x46, uint8_t(p), uint8_t(p >> 8), 0x81, 2});
        };
        axis(0x30, mmX);
        axis(0x31, mmY);
        add({5, 13});
        axis(0x48, mmX);
        axis(0x49, mmY);
        add({0x65, 0, 0x55, 0, 0x45, 0, 0xc0});
    }
    add({9, 0x54, 0x25, 127, 0x75, 8, 0x95, 1, 0x81, 2, 0x85, 2, 9, 0x55, 0x25, count, 0xb1, 2, 0xc0});
    return b;
}

class Translator {
    Frame old = blank();
    std::array<uint8_t, count> ids{};
    unsigned candidate = 1;
    uint8_t fresh() {
        for (;;) {
            uint8_t id = candidate;
            candidate = candidate % 29 + 1;
            if (std::find(ids.begin(), ids.end(), id) == ids.end())
                return id;
        }
    }
    Contact make(int i, Slot v, bool down) const {
        // Tip and In Range fall together. Keeping either set past the
        // lift can leave a contact alive even after AppKit saw an up.
        return {uint8_t(down ? 7 : 4), ids[i], v.x, v.y, v.w, v.h};
    }

  public:
    bool active() const {
        for (auto &s : old.slot)
            if (s.tracking >= 0)
                return true;
        return false;
    }
    // Finish all discontinued contacts before allocating IDs. This handles a
    // slot being reused in a single SYN_REPORT even with all 10 slots occupied.
    template <typename Send> bool accept(const Frame &f, Send send) {
        if (!valid(f))
            return false;
        Report end{}, cur{};
        bool up = false, begin = false, change = false;
        for (int i = 0; i < count; i++) {
            auto a = old.slot[i], b = f.slot[i];
            if (a.tracking >= 0) {
                bool same = a.tracking == b.tracking;
                end.finger[end.used++] = make(i, same ? b : a, same);
                up |= !same;
                change |= same && std::memcmp(&a, &b, sizeof a) != 0;
            }
            begin |= b.tracking >= 0 && a.tracking != b.tracking;
        }
        if (up && !send(end))
            return false;
        for (int i = 0; i < count; i++) {
            auto b = f.slot[i];
            if (b.tracking >= 0) {
                if (old.slot[i].tracking != b.tracking)
                    ids[i] = fresh();
                cur.finger[cur.used++] = make(i, b, true);
            } else
                ids[i] = 0;
        }
        old = f;
        if (begin || (!up && change) || (up && !cur.used))
            return send(cur);
        return true;
    }
};
} // namespace xps
