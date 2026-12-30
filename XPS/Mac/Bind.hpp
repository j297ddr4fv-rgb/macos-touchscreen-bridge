// SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
// SPDX-License-Identifier: LicenseRef-MITNC-1.0
// Bind only the XPS panel we create. No registry-wide property edits.
#pragma once
#import <IOKit/IOKitLib.h>
#import <IOKit/IOMessage.h>
#import <Foundation/Foundation.h>
#include <atomic>
#include <vector>
#include <cstring>
#include "USB.hpp"

namespace xps {
class Binding {
    NSString *uuid;
    NSNumber *display;
    dispatch_queue_t q = dispatch_queue_create(
        "local.xps.usb.binding",
        dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL, QOS_CLASS_USER_INTERACTIVE, 0));
    IONotificationPortRef notify = nullptr;
    std::vector<io_iterator_t> listeners;
    bool armed = false;
    static id read(io_registry_entry_t d, CFStringRef k) {
        return CFBridgingRelease(IORegistryEntryCreateCFProperty(d, k, kCFAllocatorDefault, 0));
    }
    static bool owns(io_registry_entry_t node) {
        io_registry_entry_t cur = node;
        IOObjectRetain(cur);
        for (int n = 0; n < 9 && cur; n++) {
            if (IOObjectConformsTo(cur, "IOUSBHostDevice")) {
                bool match = [read(cur, CFSTR("idVendor")) isEqual:@(vid)] &&
                             [read(cur, CFSTR("idProduct")) isEqual:@(pid)] &&
                             [read(cur, CFSTR("USB Serial Number")) isEqual:@"XPS-ELAN-4216-DIRECT-01"] &&
                             [read(cur, CFSTR("USB Product Name")) isEqual:@"XPS Direct Touch"];
                IOObjectRelease(cur);
                return match;
            }
            io_registry_entry_t parent = 0;
            IORegistryEntryGetParentEntry(cur, kIOServicePlane, &parent);
            IOObjectRelease(cur);
            cur = parent;
        }
        if (cur)
            IOObjectRelease(cur);
        return false;
    }
    void update(io_object_t node) {
        if (!armed || !owns(node))
            return;
        io_name_t cls = {};
        IOObjectGetClass(node, cls);
        uint64_t rid = 0;
        IORegistryEntryGetRegistryEntryID(node, &rid);
        if (IOObjectConformsTo(node, "IOHIDEventService")) {
            serviceId = rid;
            return;
        }
        if (!IOObjectConformsTo(node, "IOHIDDevice"))
            return;
        NSDictionary *settings =
            @{@"displayUUID" : uuid,
              @"CGDirectDisplayID" : display,
              @"DigitizerCollectionDispatch" : @YES};
        auto st = IORegistryEntrySetCFProperties(node, (__bridge CFDictionaryRef)settings);
        bool ok = [read(node, CFSTR("displayUUID")) isEqual:uuid];
        fprintf(stderr, "bind %s %llx result=%08x readback=%d\n", cls, rid, st, int(ok));
        if (ok)
            configured = true;
    }
    static void drain(void *data, io_iterator_t it) {
        @autoreleasepool {
            auto *b = static_cast<Binding *>(data);
            while (auto node = IOIteratorNext(it)) {
                b->update(node);
                IOObjectRelease(node);
            }
        }
    }

  public:
    std::atomic<uint64_t> serviceId{0};
    std::atomic<bool> configured{false};
    Binding(NSString *id, NSNumber *did) : uuid([id copy]), display(did) {}
    bool start() {
        if (![[NSUUID alloc] initWithUUIDString:uuid])
            return false;
        notify = IONotificationPortCreate(kIOMainPortDefault);
        if (!notify)
            return false;
        IONotificationPortSetDispatchQueue(notify, q);
        for (auto cls : {"IOHIDDevice", "IOHIDEventService"}) {
            io_iterator_t it = 0;
            auto kr = IOServiceAddMatchingNotification(notify, kIOFirstPublishNotification,
                                                       IOServiceMatching(cls), drain, this, &it);
            if (kr != KERN_SUCCESS) {
                fprintf(stderr, "cannot listen for %s: %x\n", cls, kr);
                return false;
            }
            listeners.push_back(it);
            dispatch_sync(q, ^{
                drain(this, it);
            });
        }
        dispatch_sync(q, ^{
            armed = true;
        });
        return true;
    }
    ~Binding() {
        if (!notify)
            return;
        dispatch_sync(q, ^{
            armed = false;
        });
        IONotificationPortDestroy(notify);
        dispatch_sync(q, ^{
                      });
        for (auto it : listeners)
            IOObjectRelease(it);
    }
};
} // namespace xps
