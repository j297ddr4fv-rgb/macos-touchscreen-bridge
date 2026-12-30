// SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
// SPDX-License-Identifier: LicenseRef-MITNC-1.0
// Local pipe -> one dedicated XPS digitizer. No listener, process launching,
// code loading from user-provided paths, or mouse/keyboard report support.
#import <AppKit/AppKit.h>
#import <IOKit/hid/IOHIDKeys.h>
#import <IOKit/hidsystem/IOHIDEventSystemClient.h>
#import <IOKit/hidsystem/IOHIDServiceClient.h>
#include <atomic>
#include <chrono>
#include <csignal>
#include <cstdio>
#include <dlfcn.h>
#include <mach/mach_time.h>
#include <poll.h>
#include <unistd.h>
#include "Bind.hpp"
using namespace xps;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
namespace {
constexpr char panel[] = "XPS-HEVC-60";
NSString *const product = @"XPS Direct Touch";
static volatile sig_atomic_t stop = 0;
static std::atomic<bool> changed{false};
void shutdownRequest(int) {
    stop = 1;
}
void changedDisplays(CGDirectDisplayID, CGDisplayChangeSummaryFlags, void *) {
    changed = true;
}
NSString *uuidFor(CGDirectDisplayID d) {
    using UUIDFn = CFUUIDRef (*)(CGDirectDisplayID);
    static auto lib =
        dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight", RTLD_NOW | RTLD_LOCAL);
    static auto fn = (UUIDFn)dlsym(lib ? lib : RTLD_DEFAULT, "CGDisplayCreateUUIDFromDisplayID");
    if (!fn)
        return nil;
    CFUUIDRef uuid = fn(d);
    if (!uuid)
        return nil;
    NSString *value = CFBridgingRelease(CFUUIDCreateString(nullptr, uuid));
    CFRelease(uuid);
    return value;
}
void printJSON(NSDictionary *d) {
    NSData *s = [NSJSONSerialization dataWithJSONObject:d options:0 error:nil];
    fwrite(s.bytes, 1, s.length, stdout);
    putchar('\n');
    fflush(stdout);
}
NSArray *ourServices() {
    NSMutableArray *all = [NSMutableArray array];
    IOHIDEventSystemClientRef client = IOHIDEventSystemClientCreateSimpleClient(nullptr);
    if (client) {
        NSArray *services = CFBridgingRelease(IOHIDEventSystemClientCopyServices(client));
        for (id obj in services) {
            IOHIDServiceClientRef svc = (__bridge IOHIDServiceClientRef)obj;
            auto get = [&](CFStringRef k) -> id {
                return CFBridgingRelease(IOHIDServiceClientCopyProperty(svc, k));
            };
            if (![get(CFSTR("Product")) isEqual:product])
                continue;
            id uid = get(CFSTR("displayUUID"));
            [all addObject:@{
                @"uuid" : uid ? [uid description] : @"",
                @"registry" : (__bridge id)IOHIDServiceClientGetRegistryID(svc) ?: @0,
                @"page" : get(CFSTR("PrimaryUsagePage")) ?: @0,
                @"usage" : get(CFSTR("PrimaryUsage")) ?: @0
            }];
        }
        CFRelease(client);
    }
    return all;
}
NSDictionary *screenInfo() {
    NSMutableArray *screens = [NSMutableArray array];
    for (NSScreen *s in NSScreen.screens) {
        NSNumber *idx = s.deviceDescription[@"NSScreenNumber"];
        CGDirectDisplayID d = idx.unsignedIntValue;
        [screens addObject:@{
            @"name" : s.localizedName,
            @"id" : idx,
            @"uuid" : uuidFor(d) ?: @"",
            @"main" : @(CGDisplayIsMain(d)),
            @"active" : @(CGDisplayIsActive(d)),
            @"mirrored" : @(CGDisplayIsInMirrorSet(d)),
            @"caps" : @(s.touchCapabilities),
            @"scale" : @(s.backingScaleFactor),
            @"width" : @(s.frame.size.width),
            @"height" : @(s.frame.size.height)
        }];
    }
    return @{@"protocol" : @1, @"transport" : @"usb", @"screens" : screens, @"services" : ourServices()};
}
class Device {
    Binding binding;
    Bus bus;

  public:
    unsigned submitted = 0;
    Device(NSString *uuid, NSNumber *did) : binding(uuid, did), bus(false) {}
    bool create() {
        if (!binding.start() || !bus.start())
            return false;
        for (int i = 0; i < 200 && !stop && !changed && !bus.failed; i++) {
            if (bus.reading && binding.configured && binding.serviceId)
                return true;
            usleep(10000);
        }
        return false;
    }
    uint64_t idNumber() {
        return binding.serviceId;
    }
    bool writeReport(const Report &report) {
        if (!bus.push(report))
            return false;
        submitted++;
        return true;
    }
    void flush() {
        for (int i = 0; i < 25 && bus.sent < submitted && !bus.failed; i++)
            usleep(4000);
        fprintf(stderr, "HID reports submitted=%u completed=%u\n", submitted, bus.sent.load());
    }
    bool healthy() const {
        return !bus.failed;
    }
};
int receive(Device *device) {
    Frame f{};
    size_t pos = 0;
    uint32_t expected = 0;
    Translator tr;
    auto send = [&](const Report &r) {
        if (device)
            return device->writeReport(r);
        return fwrite(&r, 1, sizeof r, stdout) == sizeof r && fflush(stdout) == 0;
    };
    int result = 0;
    auto deadline = Clock::now() + 12s;
    auto modifiersSince = Clock::time_point::max();
    auto nextCheck = Clock::now();
    while (!stop && !changed) {
        if (device && (!device->healthy() || Clock::now() > deadline)) {
            result = 8;
            break;
        }
        if (device && Clock::now() >= nextCheck) {
            nextCheck = Clock::now() + 45ms;
            // Independent emergency stop, even when GUI input is not responding.
            // This reads only the current modifier mask. No keyboard event tap.
            constexpr uint64_t mods = kCGEventFlagMaskControl | kCGEventFlagMaskAlternate;
            if ((CGEventSourceFlagsState(kCGEventSourceStateCombinedSessionState) & mods) == mods) {
                if (modifiersSince == Clock::time_point::max())
                    modifiersSince = Clock::now();
                else if (Clock::now() - modifiersSince > 1200ms) {
                    result = 11;
                    break;
                }
            } else
                modifiersSince = Clock::time_point::max();
        }
        pollfd p{STDIN_FILENO, POLLIN, 0};
        int n = poll(&p, 1, 40);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            result = 6;
            break;
        }
        if (!n)
            continue;
        auto k = read(STDIN_FILENO, reinterpret_cast<char *>(&f) + pos, sizeof f - pos);
        if (k < 0 && errno == EINTR)
            continue;
        if (k <= 0) {
            if (k < 0 || pos)
                result = 6;
            break;
        }
        pos += k;
        if (pos != sizeof f)
            continue;
        pos = 0;
        if (changed || stop)
            break;
        if (f.serial != expected++ || !valid(f)) {
            result = 7;
            break;
        }
        applyPanelScale(f);
        if (!tr.accept(f, send)) {
            result = 9;
            break;
        }
        deadline = Clock::now() + 600ms;
    }
    if (tr.active() && !tr.accept(blank(), send))
        result = 9;
    if (device) {
        device->flush();
        if (!device->healthy() && !result)
            result = 9;
    }
    if (changed)
        return 10;
    return result;
}
} // namespace
int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 2) {
            fprintf(stderr, "XPSTouch --status | --attach | --serve | --pack | --descriptor\n");
            return 2;
        }
        signal(SIGINT, shutdownRequest);
        signal(SIGTERM, shutdownRequest);
        signal(SIGHUP, shutdownRequest);
        signal(SIGPIPE, SIG_IGN);
        if (!strcmp(argv[1], "--descriptor")) {
            auto x = descriptor();
            return fwrite(x.data(), 1, x.size(), stdout) == x.size() ? 0 : 1;
        }
        if (!strcmp(argv[1], "--pack"))
            return receive(nullptr);
        if (!strcmp(argv[1], "--status")) {
            printJSON(screenInfo());
            return 0;
        }
        bool attach = !strcmp(argv[1], "--attach");
        bool soak = !strcmp(argv[1], "--soak");
        if (!attach && !soak && strcmp(argv[1], "--serve"))
            return 2;
        if (geteuid() != 0) {
            fprintf(stderr, "USB host permission required\n");
            return 3;
        }
        if (CGDisplayRegisterReconfigurationCallback(changedDisplays, nullptr) != kCGErrorSuccess)
            return 3;
        NSDictionary *info = screenInfo();
        NSDictionary *target = nil;
        if ([info[@"services"] count]) {
            fprintf(stderr, "Already attached\n");
            return 3;
        }
        for (NSDictionary *s in info[@"screens"])
            if ([s[@"name"] isEqual:@(panel)]) {
                if (target || [s[@"main"] boolValue] || [s[@"mirrored"] boolValue] ||
                    ![s[@"active"] boolValue] || [s[@"uuid"] length] != 36 ||
                    [s[@"width"] doubleValue] != 1440 || [s[@"height"] doubleValue] != 900 ||
                    [s[@"scale"] doubleValue] != 2) {
                    fprintf(stderr, "Unsafe or ambiguous target\n");
                    return 3;
                }
                target = s;
            }
        if (!target || changed || [target[@"caps"] unsignedIntValue] ||
            [NSProcessInfo processInfo].operatingSystemVersion.majorVersion != 27) {
            fprintf(stderr, "XPS display unavailable\n");
            return 3;
        }
        Device d(target[@"uuid"], target[@"id"]);
        if (!d.create()) {
            printJSON(@{@"ready" : @NO, @"error" : @"USB touchscreen unavailable"});
            return 4;
        }
        for (int i = 0; i < 40 && !stop && !changed; i++)
            usleep(10000);
        if (changed || stop)
            return 10;
        printJSON(@{
            @"ready" : @YES,
            @"target" : target,
            @"registry" : @(d.idNumber()),
            @"services" : ourServices()
        });
        if (attach) {
            for (int i = 0; i < 100 && !changed && !stop; i++) {
                pollfd p{0, POLLIN, 0};
                if (poll(&p, 1, 50) > 0)
                    break;
            }
            return changed ? 10 : 0;
        }
        if (soak) {
            for (int i = 0; i < 8192 && !changed && !stop && d.healthy(); i++) {
                if (!d.writeReport(Report{}))
                    break;
                usleep(3400);
            }
            d.flush();
            return d.healthy() ? 0 : 1;
        }
        return receive(&d);
    }
}
