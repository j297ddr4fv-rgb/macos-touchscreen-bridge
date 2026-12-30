// SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
// SPDX-License-Identifier: LicenseRef-MITNC-1.0
// One local high-speed USB touch panel implemented with Apple's user-mode
// controller interface. No USB passthrough, remote control transfers or sockets.
#pragma once
#import <IOUSBHost/IOUSBHost.h>
#import <mach/mach_time.h>
#include <atomic>
#include <deque>
#include <cstdio>
#include "Reports.hpp"

namespace xps {
using Message = IOUSBHostCIMessage;
using Controller = IOUSBHostControllerInterface;
using Port = IOUSBHostCIPortStateMachine;
using Peripheral = IOUSBHostCIDeviceStateMachine;
using Endpoint = IOUSBHostCIEndpointStateMachine;
constexpr auto good = IOUSBHostCIMessageStatusSuccess;
constexpr auto stalled = IOUSBHostCIMessageStatusStallError;
constexpr uint16_t vid = 0x1209, pid = 0xe721;

struct USBPanel {
    const Bytes map = descriptor();
    uint8_t config = 0, idle = 0;
    uint8_t protocol = 1;
    Report last{};
    static Bytes str(const char *s) {
        Bytes b{2, 3};
        while (*s) {
            b.push_back(*s++);
            b.push_back(0);
            b[0] += 2;
        }
        return b;
    }
    Bytes hid() const {
        return {9, 0x21, 0x11, 1, 0, 1, 0x22, uint8_t(map.size()), uint8_t(map.size() >> 8)};
    }
    Bytes desc(int type, int idx) const {
        switch (type) {
        case 1:
            return {
                18, 1, 0, 2, 0, 0, 0, 64, uint8_t(vid), uint8_t(vid >> 8), uint8_t(pid), uint8_t(pid >> 8),
                0,  1, 1, 2, 3, 1};
        case 6:
            return {10, 6, 0, 2, 0, 0, 0, 64, 1, 0};
        case 2:
        case 7: {
            Bytes b{9, uint8_t(type), 34, 0, 1, 1, 0, 0x80, 25, 9, 4, 0, 0, 1, 3, 0, 0, 0};
            auto h = hid();
            b.insert(b.end(), h.begin(), h.end());
            b.insert(b.end(),
                     {7, 5, 0x81, 3, uint8_t(type == 2 ? 128 : 64), 0, uint8_t(type == 2 ? 4 : 1)});
            return b;
        }
        case 3:
            switch (idx) {
            case 0:
                return {4, 3, 9, 4};
            case 1:
                return str("XPS");
            case 2:
                return str("XPS Direct Touch");
            case 3:
                return str("XPS-ELAN-4216-DIRECT-01");
            default:
                return {};
            }
        case 0x21:
            return hid();
        case 0x22:
            return map;
        default:
            return {};
        }
    }
    bool request(uint64_t setup, Bytes &response) {
        uint8_t bm = setup, op = setup >> 8;
        uint16_t value = setup >> 16;
        response.clear();
        if ((bm & 0x60) == 0) {
            if (op == 6 && (bm & 0x80)) {
                response = desc(value >> 8, value & 255);
                return !response.empty();
            }
            if (op == 0 && (bm & 0x80)) {
                response = {0, 0};
                return true;
            }
            if (op == 8 && bm == 0x80) {
                response = {config};
                return true;
            }
            if (op == 9 && bm == 0 && value <= 1) {
                config = value;
                return true;
            }
            if (op == 10 && bm == 0x81) {
                response = {0};
                return true;
            }
            if (op == 11 && bm == 1)
                return value == 0;
            if (op == 5 && bm == 0)
                return true;
            if ((op == 1 || op == 3) && !(bm & 0x80))
                return true;
        }
        if (bm == 0xa1) {
            if (op == 1 && value == 0x0302) {
                response = {2, count};
                return true;
            }
            if (op == 1 && value == 0x0101) {
                const auto *ptr = reinterpret_cast<const uint8_t *>(&last);
                response.assign(ptr, ptr + sizeof(last));
                return true;
            }
            if (op == 2) {
                response = {idle};
                return true;
            }
            if (op == 3) {
                response = {protocol};
                return true;
            }
        }
        if (bm == 0x21) {
            if (op == 10) {
                idle = uint8_t(value >> 8);
                return true;
            }
            if (op == 11) {
                protocol = uint8_t(value);
                return value <= 1;
            }
        }
        return false;
    }
};
class Bus {
    dispatch_queue_t q = dispatch_queue_create("local.xps.panel.usb", DISPATCH_QUEUE_SERIAL);
    Controller *controller = nil;
    Peripheral *dev = nil;
    Endpoint *control = nil, *input = nil;
    bool stopping = false;
    USBPanel panel;
    std::deque<Report> fifo;
    uint64_t setup = 0;
    bool success = false;
    Bytes response;
    const bool verbose;
    void error(const char *op, NSError *e) {
        fprintf(stderr, "USB %s: %s\n", op, e ? e.localizedDescription.UTF8String : "invalid state");
        failed.store(true);
    }
    void command(Controller *c, Message msg) {
        NSError *e = nil;
        auto t = IOUSBHostCIMessageTypeFromMessage(&msg);
        if (verbose)
            fprintf(stderr, "command %02x selector %x\n", t, msg.data0);
        BOOL ok = NO;
        if (t < IOUSBHostCIMessageTypePortPowerOn) {
            auto sm = c.controllerStateMachine;
            if (t == IOUSBHostCIMessageTypeControllerFrameNumber) {
                mach_timebase_info_data_t tb;
                mach_timebase_info(&tb);
                uint64_t unit = 1000000ull * tb.denom / tb.numer, frame = mach_absolute_time() / unit;
                ok = [sm respondToCommand:&msg status:good frame:frame timestamp:frame * unit error:&e];
            } else
                ok = [sm respondToCommand:&msg status:good error:&e];
        } else if (t < IOUSBHostCIMessageTypeDeviceCreate) {
            Port *p = [c getPortStateMachineForCommand:&msg error:&e];
            if (!p || ![p inspectCommand:&msg error:&e]) {
                error("port", e);
                return;
            }
            if (t == IOUSBHostCIMessageTypePortPowerOn)
                p.powered = YES;
            if (t == IOUSBHostCIMessageTypePortPowerOff)
                p.powered = NO;
            if (t == IOUSBHostCIMessageTypePortReset || t == IOUSBHostCIMessageTypePortResume ||
                t == IOUSBHostCIMessageTypePortSuspend || t == IOUSBHostCIMessageTypePortDisable) {
                auto link = t == IOUSBHostCIMessageTypePortSuspend   ? IOUSBHostCILinkStateU3
                            : t == IOUSBHostCIMessageTypePortDisable ? IOUSBHostCILinkStateDisabled
                                                                     : IOUSBHostCILinkStateU0;
                if (t == IOUSBHostCIMessageTypePortReset) {
                    panel.config = 0;
                    fifo.clear();
                }
                if (![p updateLinkState:link
                                         speed:IOUSBHostCIDeviceSpeedHigh
                        inhibitLinkStateChange:NO
                                         error:&e]) {
                    error("link", e);
                    return;
                }
            }
            ok = [p respondToCommand:&msg status:good error:&e];
            if (ok && !stopping && t == IOUSBHostCIMessageTypePortPowerOn)
                p.connected = YES;
        } else if (t < IOUSBHostCIMessageTypeEndpointCreate) {
            if (t == IOUSBHostCIMessageTypeDeviceCreate) {
                dev = [[Peripheral alloc] initWithInterface:c command:&msg error:&e];
                ok = [dev respondToCommand:&msg status:good deviceAddress:1 error:&e];
            } else {
                ok = [dev respondToCommand:&msg status:good error:&e];
                if (t == IOUSBHostCIMessageTypeDeviceDestroy) {
                    dev = nil;
                    control = nil;
                    input = nil;
                    reading = false;
                }
            }
        } else {
            unsigned a = (msg.data0 >> 8) & 255;
            if (t == IOUSBHostCIMessageTypeEndpointCreate) {
                Endpoint *ep = [[Endpoint alloc] initWithInterface:c command:&msg error:&e];
                if (a == 0)
                    control = ep;
                else if (a == 129)
                    input = ep;
                else {
                    [ep respondToCommand:&msg status:IOUSBHostCIMessageStatusBadArgument error:&e];
                    error("unexpected endpoint", e);
                    return;
                }
            }
            Endpoint *ep = a == 0 ? control : input;
            if (a == 129 &&
                (t == IOUSBHostCIMessageTypeEndpointPause || t == IOUSBHostCIMessageTypeEndpointDestroy)) {
                reading = false;
                auto m = ep.endpointState == IOUSBHostCIEndpointStateActive ? ep.currentTransferMessage
                                                                            : nullptr;
                if (m && (m->control & IOUSBHostCIMessageControlValid) &&
                    IOUSBHostCIMessageTypeFromMessage(m) == IOUSBHostCIMessageTypeNormalTransfer) {
                    if (![ep enqueueTransferCompletionForMessage:m
                                                          status:IOUSBHostCIMessageStatusEndpointStopped
                                                  transferLength:0
                                                           error:&e])
                        error("stop IN", e);
                }
            }
            ok = [ep respondToCommand:&msg status:good error:&e];
            if (t == IOUSBHostCIMessageTypeEndpointDestroy) {
                if (a == 0)
                    control = nil;
                else {
                    input = nil;
                    fifo.clear();
                }
            }
        }
        if (!ok)
            error("command", e);
    }
    void pump(Endpoint *ep) {
        for (unsigned i = 0; i < 256 && ep.endpointState == IOUSBHostCIEndpointStateActive; i++) {
            auto m = ep.currentTransferMessage;
            if (!m || !(m->control & IOUSBHostCIMessageControlValid))
                return;
            auto t = IOUSBHostCIMessageTypeFromMessage(m);
            auto status = good;
            size_t actual = 0;
            auto size = m->data0 & IOUSBHostCINormalTransferData0Length;
            auto *dst = reinterpret_cast<uint8_t *>(m->data1);
            if (t == IOUSBHostCIMessageTypeLink) {
                if (m->control & IOUSBHostCIMessageControlNoResponse)
                    return;
                NSError *linkError = nil;
                if (![ep enqueueTransferCompletionForMessage:m
                                                      status:good
                                              transferLength:0
                                                       error:&linkError]) {
                    error("ring link", linkError);
                    return;
                }
                continue;
            }
            if (ep == control) {
                if (t == IOUSBHostCIMessageTypeSetupTransfer) {
                    setup = m->data1;
                    success = panel.request(setup, response);
                    if (verbose)
                        fprintf(stderr, "control %02x/%02x value=%04x len=%u ok=%d\n",
                                unsigned(setup & 255), unsigned((setup >> 8) & 255),
                                unsigned((setup >> 16) & 65535), unsigned(setup >> 48), success);
                } else if (t == IOUSBHostCIMessageTypeNormalTransfer) {
                    if (!success)
                        status = stalled;
                    else if (setup & 128) {
                        actual = std::min<size_t>({size, setup >> 48, response.size()});
                        if (actual && dst)
                            std::memcpy(dst, response.data(), actual);
                        else if (actual) {
                            actual = 0;
                            status = stalled;
                        }
                    } else
                        actual = std::min<size_t>(size, setup >> 48);
                } else if (t == IOUSBHostCIMessageTypeStatusTransfer) {
                    if (!success)
                        status = stalled;
                    setup = 0;
                    success = false;
                    response.clear();
                } else {
                    error("unsupported control transfer", nil);
                    return;
                }
            } else {
                if (t != IOUSBHostCIMessageTypeNormalTransfer || size < sizeof(Report) || !dst) {
                    fprintf(stderr,
                            "IN state t=%x valid=%x size=%u dst=%d ep=%lu completed=%u queued=%zu\n", t,
                            m->control, size, dst != nullptr, ep.endpointAddress, sent.load(), fifo.size());
                    error("IN contract", nil);
                    return;
                }
                reading = true;
                if (fifo.empty())
                    return;
                panel.last = fifo.front();
                fifo.pop_front();
                actual = sizeof(Report);
                std::memcpy(dst, &panel.last, actual);
            }
            NSError *e = nil;
            if (![ep enqueueTransferCompletionForMessage:m status:status transferLength:actual error:&e]) {
                error("transfer", e);
                return;
            }
            if (ep == input && actual)
                sent++;
            if (status != good)
                return;
        }
    }
    void ring(IOUSBHostCIDoorbell bell) {
        auto a = (bell >> 8) & 255;
        Endpoint *ep = a == 0 ? control : input;
        NSError *e = nil;
        if (!ep || ![ep processDoorbell:bell error:&e]) {
            error("doorbell", e);
            return;
        }
        pump(ep);
    }

  public:
    std::atomic<bool> failed{false}, reading{false};
    std::atomic<unsigned> sent{0};
    explicit Bus(bool debug = false) : verbose(debug) {}
    Bus(const Bus &) = delete;
    bool start() {
        constexpr uint32_t flags = IOUSBHostCIMessageControlNoResponse | IOUSBHostCIMessageControlValid;
        const Message caps[] = {{IOUSBHostCIMessageTypeControllerCapabilities | flags |
                                     (1u << IOUSBHostCICapabilitiesMessageControlPortCountPhase),
                                 (1u << IOUSBHostCICapabilitiesMessageData0CommandTimeoutThresholdPhase) |
                                     (2u << IOUSBHostCICapabilitiesMessageData0ConnectionLatencyPhase),
                                 0},
                                {IOUSBHostCIMessageTypePortCapabilities | flags |
                                     (1u << IOUSBHostCIPortCapabilitiesMessageControlPortNumberPhase),
                                 62u << IOUSBHostCIPortCapabilitiesMessageData0MaxPowerPhase, 0}};
        NSError *e = nil;
        controller = [[Controller alloc] initWithCapabilities:[NSData dataWithBytes:caps length:sizeof caps]
            queue:q
            interruptRateHz:1000
            error:&e
            commandHandler:^(Controller *c, Message m) {
                @autoreleasepool {
                    command(c, m);
                }
            }
            doorbellHandler:^(Controller *, IOUSBHostCIDoorbell *bells, uint32_t n) {
                @autoreleasepool {
                    for (uint32_t i = 0; i < n; i++)
                        ring(bells[i]);
                }
            }
            interestHandler:nullptr];
        if (!controller) {
            error("create", e);
            return false;
        }
        return true;
    }
    bool push(Report r) {
        dispatch_sync(q, ^{
            if (stopping || failed || !reading || fifo.size() >= 16) {
                failed = true;
                return;
            }
            fifo.push_back(r);
            pump(input);
        });
        return !failed;
    }
    ~Bus() {
        if (!controller)
            return;
        dispatch_sync(q, ^{
            stopping = true;
            Port *p = [controller getPortStateMachineForPort:1 error:nil];
            if (p.connected)
                p.connected = NO;
        });
        usleep(180000);
        [controller destroy];
        dispatch_sync(q, ^{
            input = nil;
            control = nil;
            dev = nil;
        });
        controller = nil;
    }
};
} // namespace xps
