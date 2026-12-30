// SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
// SPDX-License-Identifier: LicenseRef-MITNC-1.0
// Compile together with SDK/XPSTouch.swift. No device is opened and no touches are posted.
import AppKit

private final class Flipped: NSView {
    override var isFlipped: Bool { true }
}

@main struct CoordinateTest {
    static func near(_ a: CGPoint, _ b: CGPoint) -> Bool {
        abs(a.x - b.x) < 0.3 && abs(a.y - b.y) < 0.3
    }

    @MainActor static func main() throws {
        let data = Array(FileHandle.standardInput.readDataToEndOfFile())
        precondition(!data.isEmpty && data.count % XPSTouch.reportSize == 0)
        let frame = CGRect(x: -1440, y: 180, width: 1440, height: 900)
        var reports = [[XPSTouch.Contact]]()
        for offset in stride(from: 0, to: data.count, by: XPSTouch.reportSize) {
            let raw = Array(data[offset..<(offset + XPSTouch.reportSize)])
            let contacts = raw.withUnsafeBufferPointer(XPSTouch.decode)
            precondition(contacts != nil)
            reports.append(contacts!)
        }
        // Ten distinct fingers, half lifted at once, then fully released.
        precondition(reports.count == 4 && reports.map(\.count) == [10, 5, 0, 0])
        let targets = [(720,450), (0,0), (1439,899), (0,899), (1439,0),
                       (72,54), (392,258), (1048,642), (1368,846), (1368,54)]
        for (touch, target) in zip(reports[0], targets) {
            let p = touch.screenPoint(in: frame)
            let expected = CGPoint(x: frame.minX + CGFloat(target.0), y: frame.maxY - CGFloat(target.1))
            precondition(near(p, expected), "wrong position: \(p), expected \(expected)")
        }
        precondition(reports[1].map(\.id) == Array(reports[0].suffix(5)).map(\.id))
        let first = Array(data.prefix(102))
        var bad = first
        bad[0] = 3
        precondition(bad.withUnsafeBufferPointer(XPSTouch.decode) == nil)
        bad = first; bad[101] = 11
        precondition(bad.withUnsafeBufferPointer(XPSTouch.decode) == nil)
        bad = first; bad[12] = bad[2]
        precondition(bad.withUnsafeBufferPointer(XPSTouch.decode) == nil)
        bad = first; bad[4] = 0x40
        precondition(bad.withUnsafeBufferPointer(XPSTouch.decode) == nil)
        precondition(Array(first.dropLast()).withUnsafeBufferPointer(XPSTouch.decode) == nil)
        print("PASS 10 contacts, partial/complete lift, flipped screen origin and malformed reports")
        if CommandLine.arguments.contains("--view") {
            let app = NSApplication.shared
            app.setActivationPolicy(.prohibited)
            guard let screen = NSScreen.screens.first(where: { $0.localizedName == XPSTouch.displayName })
            else { fatalError("XPS not attached") }
            let f = screen.frame
            let win = NSWindow(contentRect: NSRect(x:f.minX + 123, y:f.minY + 94, width:990,height:630),
                               styleMask:[.titled,.resizable], backing:.buffered, defer:false)
            win.isReleasedWhenClosed = false
            let container = NSView(frame: NSRect(x:37,y:61,width:903,height:510))
            win.contentView!.addSubview(container)
            let a = Flipped(frame: NSRect(x:13,y:42,width:842,height:400))
            let b = NSView(frame:a.frame)
            container.addSubview(a);container.addSubview(b)
            for delta in [0.0, 64.0] {
                win.setFrameOrigin(NSPoint(x:f.minX+123+delta, y:f.minY+94+delta))
                precondition(!win.isVisible && !win.isKeyWindow)
                let root = win.contentRect(forFrameRect:win.frame)
                let logical = NSPoint(x:f.minX+720-root.minX-37-13, y:f.maxY-450-root.minY-61-42)
                let flipped = first.withUnsafeBufferPointer { XPSTouch.touches($0, in:a) }!
                let regular = first.withUnsafeBufferPointer { XPSTouch.touches($0, in:b) }!
                precondition(near(regular[0].location, logical))
                precondition(near(flipped[0].location,CGPoint(x:logical.x,y:400-logical.y)))
                precondition(!a.bounds.contains(flipped[1].location))
                precondition(flipped.count == 10 && regular.count == 10)
            }
            print("PASS real XPS geometry, hidden titled window, moved window, nested flipped and regular views")
        }
    }
}
