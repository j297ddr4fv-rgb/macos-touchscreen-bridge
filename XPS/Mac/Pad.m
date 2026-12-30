// SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
// SPDX-License-Identifier: LicenseRef-MITNC-1.0
// AppKit test target. Active only during an explicit test, on the XPS display.
#import <AppKit/AppKit.h>
#include <signal.h>
#include <mach/mach_time.h>
#include <unistd.h>
#include <poll.h>
static int touches = 0, gestures = 0, mouse = 0, callbacks = 0;
static NSWindow *panel = nil;
static BOOL first = YES;
static BOOL grid = NO;
static BOOL manual = NO;
static mach_timebase_info_data_t tb;
static uint64_t nowNS(void) {
    return mach_absolute_time() * tb.numer / tb.denom;
}
static int actions = 0;
static NSString *pointString(NSPoint p) {
    return [NSString stringWithFormat:@"%.1f,%.1f", p.x, p.y];
}
static void record(NSEvent *event) {
    if (event.type == NSEventTypeDirectTouch) {
        NSSet<NSTouch *> *all = [event touchesMatchingPhase:NSTouchPhaseAny inView:nil];
        printf("DIRECT type=%lu contacts=%zu window=%ld mine=%u ", event.type, all.count,
               event.windowNumber, event.window == panel);
        for (NSTouch *t in all) {
            printf("id=%lu type=%ld phase=%lu pos=%s device=%d ", (unsigned long)t.identity.hash, t.type,
                   t.phase, pointString([t locationInView:panel.contentView]).UTF8String, t.device != nil);
            if (t.type == NSTouchTypeDirect && event.window == panel)
                touches++;
            if (first && t.device) {
                fprintf(stderr, "%s\n", [t.device description].UTF8String);
                first = NO;
            }
        }
        putchar('\n');
    }
    if (event.type == NSEventTypeLeftMouseDown || event.type == NSEventTypeLeftMouseUp ||
        event.type == NSEventTypeLeftMouseDragged) {
        mouse++;
        printf("MOUSE type=%lu\n", event.type);
    }
}
@interface TestWindow : NSWindow
@end
@implementation TestWindow
- (BOOL)canBecomeKeyWindow {
    return YES;
}
- (BOOL)canBecomeMainWindow {
    return YES;
}
@end
@interface Pad : NSView <NSGestureRecognizerDelegate>
@property (strong) NSMutableArray<NSValue *> *points;
@end
@implementation Pad
- (BOOL)gestureRecognizer:(NSGestureRecognizer *)g shouldReceiveTouch:(NSTouch *)t {
    uint64_t moment = nowNS();
    if (grid && t.type == NSTouchTypeDirect && t.phase == NSTouchPhaseBegan &&
        [g isKindOfClass:NSClickGestureRecognizer.class]) {
        NSPoint q = [t locationInView:self];
        printf("GRID %llu %.5f %.5f %d\n", moment, q.x, q.y, t.device != nil);
    }
    if (t.type == NSTouchTypeDirect) {
        touches++;
        printf("APPKIT direct=%d phase=%lu point=%s device=%d method=%s\n", t.type == NSTouchTypeDirect,
               t.phase, pointString([t locationInView:self]).UTF8String, t.device != nil,
               NSStringFromClass(g.class).UTF8String);
    }
    return YES;
}
- (BOOL)acceptsFirstMouse:(NSEvent *)event {
    return YES;
}
- (BOOL)acceptsFirstResponder {
    return NO;
}
- (void)drawRect:(NSRect)r {
    [[NSColor colorWithSRGBRed:.06 green:.11 blue:.16 alpha:.97] setFill];
    NSRectFill(self.bounds);
    NSDictionary *style = @{
        NSFontAttributeName : [NSFont systemFontOfSize:15 weight:NSFontWeightMedium],
        NSForegroundColorAttributeName : NSColor.whiteColor
    };
    [@"XPS  ·  Direct Touch" drawAtPoint:NSMakePoint(16, self.bounds.size.height - 36)
                          withAttributes:style];
    if (manual) {
        NSString *status = [NSString
            stringWithFormat:@"原生触点  %d     手势  %d     按钮  %d", touches, gestures, actions];
        [status drawAtPoint:NSMakePoint(16, 18) withAttributes:style];
        [@"在框内点两下，再用两指捏合" drawAtPoint:NSMakePoint(16, self.bounds.size.height - 67)
                                    withAttributes:style];
    }
    [[NSColor colorWithSRGBRed:.25 green:.89 blue:.76 alpha:1] setFill];
    for (NSValue *v in self.points) {
        NSPoint p = v.pointValue;
        [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(p.x - 15, p.y - 15, 30, 30)] fill];
    }
}
- (void)touch:(NSEvent *)e phase:(const char *)s {
    callbacks++;
    printf("VIEW %s\n", s);
    self.points = [NSMutableArray array];
    for (NSTouch *t in [e touchesMatchingPhase:NSTouchPhaseTouching inView:self]) {
        if (t.type == NSTouchTypeDirect)
            [self.points addObject:[NSValue valueWithPoint:[t locationInView:self]]];
    }
    self.needsDisplay = YES;
}
- (void)touchesBeganWithEvent:(NSEvent *)e {
    [self touch:e phase:"began"];
}
- (void)touchesMovedWithEvent:(NSEvent *)e {
    [self touch:e phase:"moved"];
}
- (void)touchesEndedWithEvent:(NSEvent *)e {
    [self touch:e phase:"ended"];
}
- (void)touchesCancelledWithEvent:(NSEvent *)e {
    [self touch:e phase:"cancelled"];
}
- (void)button:(id)sender {
    actions++;
    self.needsDisplay = YES;
    printf("BUTTON fired %d\n", actions);
}
- (void)action:(NSGestureRecognizer *)g {
    self.needsDisplay = YES;
    gestures++;
    printf("GESTURE %s state=%ld location=%s", NSStringFromClass(g.class).UTF8String, g.state,
           pointString([g locationInView:self]).UTF8String);
    if ([g isKindOfClass:NSMagnificationGestureRecognizer.class])
        printf(" magnitude=%.3f", [(NSMagnificationGestureRecognizer *)g magnification]);
    putchar('\n');
}
@end
int main(int argc, char **argv) {
    @autoreleasepool {
        setbuf(stdout, NULL);
        mach_timebase_info(&tb);
        grid = argc > 1 && !strcmp(argv[1], "grid");
        manual = argc > 1 && !strcmp(argv[1], "manual");
        signal(SIGPIPE, SIG_IGN);
        NSRunningApplication *previous = NSWorkspace.sharedWorkspace.frontmostApplication;
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:manual ? NSApplicationActivationPolicyAccessory
                                          : NSApplicationActivationPolicyRegular];
        NSScreen *d = nil;
        for (NSScreen *s in NSScreen.screens)
            if ([s.localizedName isEqual:@"XPS-HEVC-60"])
                d = s;
        if (!d || [d isEqual:NSScreen.screens.firstObject] ||
            !NSEqualSizes(d.frame.size, NSMakeSize(1440, 900)) || d.backingScaleFactor != 2)
            return 2;
        NSRect f = NSMakeRect(NSMidX(d.frame) - 220, NSMidY(d.frame) - 150, 440, 300);
        if (!manual)
            f = d.frame;
        pid_t active = [NSWorkspace sharedWorkspace].frontmostApplication.processIdentifier;
        panel = manual ? [[NSPanel alloc] initWithContentRect:f
                                                    styleMask:NSWindowStyleMaskBorderless |
                                                              NSWindowStyleMaskNonactivatingPanel
                                                      backing:NSBackingStoreBuffered
                                                        defer:NO]
                       : [[TestWindow alloc] initWithContentRect:f
                                                       styleMask:NSWindowStyleMaskBorderless
                                                         backing:NSBackingStoreBuffered
                                                           defer:NO];
        panel.hidesOnDeactivate = NO;
        if (manual)
            ((NSPanel *)panel).becomesKeyOnlyIfNeeded = YES;
        panel.hasShadow = NO;
        panel.level = NSFloatingWindowLevel;
        panel.releasedWhenClosed = NO;
        panel.alphaValue = .96;
        panel.collectionBehavior =
            NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary;
        Pad *v = [[Pad alloc] initWithFrame:NSMakeRect(0, 0, f.size.width, f.size.height)];
        v.allowedTouchTypes = NSTouchTypeMaskDirect;
        panel.contentView = v;
        if (manual) {
            NSButton *btn = [NSButton buttonWithTitle:@"点击测试" target:v action:@selector(button:)];
            btn.frame = NSMakeRect(154, 116, 132, 42);
            [v addSubview:btn];
        }
        if (manual || grid || (argc > 1 && !strcmp(argv[1], "gestures"))) {
            for (Class c in (
                     manual ? @[ NSPanGestureRecognizer.class, NSMagnificationGestureRecognizer.class ] : @[
                         NSClickGestureRecognizer.class, NSPanGestureRecognizer.class,
                         NSMagnificationGestureRecognizer.class
                     ])) {
                NSGestureRecognizer *g = [[c alloc] initWithTarget:v action:@selector(action:)];
                g.delegate = v;
                g.allowedTouchTypes = NSTouchTypeMaskDirect;
                [v addGestureRecognizer:g];
            }
        }
        [NSEvent addLocalMonitorForEventsMatchingMask:NSEventMaskAny
                                              handler:^NSEvent *(NSEvent *e) {
                                                  record(e);
                                                  if (e.type == NSEventTypeDirectTouch)
                                                      v.needsDisplay = YES;
                                                  return e;
                                              }];
        if (!manual) {
            [panel makeKeyAndOrderFront:nil];
            [NSApp activate];
        } else
            [panel orderFrontRegardless];
        [panel display];
        __block BOOL ready = NO;
        __block NSTimer *timer = nil;
        timer = [NSTimer
            scheduledTimerWithTimeInterval:.025
                                   repeats:YES
                                     block:^(NSTimer *sender) {
                                         if (!ready || manual)
                                             return;
                                         BOOL safe = NSApp.isActive && panel.isKeyWindow &&
                                                     [panel.screen.deviceDescription[@"NSScreenNumber"]
                                                         isEqual:d.deviceDescription[@"NSScreenNumber"]] &&
                                                     NSEqualRects(panel.frame, f);
                                         if (!safe) {
                                             printf("GUARD focus lost\n");
                                             fflush(stdout);
                                             [sender invalidate];
                                             [NSApp stop:nil];
                                             return;
                                         }
                                         struct pollfd p = {STDIN_FILENO, POLLIN, 0};
                                         if (poll(&p, 1, 0) > 0) {
                                             [sender invalidate];
                                             [NSApp stop:nil];
                                         }
                                     }];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 300 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            BOOL ok = NSEqualRects(f, panel.frame) && [panel.screen.deviceDescription[@"NSScreenNumber"]
                                                          isEqual:d.deviceDescription[@"NSScreenNumber"]];
            if (!manual)
                ok = ok && NSApp.isActive && panel.isKeyWindow;
            for (int x = -110; x <= 110; x += 55)
                for (int y = -45; y <= 45; y += 45)
                    if ([NSWindow windowNumberAtPoint:NSMakePoint(NSMidX(f) + x, NSMidY(f) + y)
                            belowWindowWithWindowNumber:0] != panel.windowNumber)
                        ok = NO;
            if (grid) {
                int xs[] = {72, 392, 720, 1048, 1368}, ys[] = {54, 258, 450, 642, 846};
                for (int g = 0; g < 5; g++) {
                    int x = xs[g];
                    for (int h = 0; h < 5; h++) {
                        int y = ys[h];
                        if ([NSWindow windowNumberAtPoint:NSMakePoint(f.origin.x + x, f.origin.y + y)
                                belowWindowWithWindowNumber:0] != panel.windowNumber)
                            ok = NO;
                    }
                }
            }
            if (!ok) {
                fprintf(stderr, "not ready, key=%d active=%d frame=%s\n", panel.keyWindow, NSApp.active,
                        NSStringFromRect(panel.frame).UTF8String);
                [NSApp stop:nil];
                return;
            }
            ready = YES;
            printf("READY %ld\n", panel.windowNumber);
        });
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (manual ? 90 : 16) * NSEC_PER_SEC),
                       dispatch_get_main_queue(), ^{
                           [NSApp stop:nil];
                       });
        [NSApp run];
        [timer invalidate];
        if (!manual && NSApp.isActive && previous.processIdentifier == active)
            [previous activateWithOptions:0];
        [panel orderOut:nil];
        printf("SUMMARY touches=%d callbacks=%d gestures=%d mouse=%d\n", touches, callbacks, gestures,
               mouse);
        return ready ? 0 : 4;
    }
}
