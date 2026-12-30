// SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
// SPDX-License-Identifier: LicenseRef-MITNC-1.0
// XPSTouch raw USB report 1 -> AppKit points. Add this file to an app target.
// Do NOT use this conversion on NSTouch.location(in:) or on mouse events.
import AppKit

public enum XPSTouch {
    public static let displayName = "XPS-HEVC-60"
    public static let reportID: UInt32 = 1
    public static let reportSize = 102
    public static let maxContacts = 10
    private static let stride = 10
    private static let logicalMax = 32767
    // Inverse of applyPanelScale in Mac/Reports.hpp, specific to this bridge.
    // This is a property of the wire format, not of an arbitrary main screen.
    public static let reportDivisor = 2

    public static var deviceMatching: CFDictionary {
        ["VendorID": 0x1209, "ProductID": 0xe721, "Product": "XPS Direct Touch"] as CFDictionary
    }

    /// A point in the target view's coordinate space. Keep id across moves.
    public struct Touch: Sendable {
        public let id: Int
        public let location: CGPoint
    }

    /// Normalized coordinates increase to the right and down from the panel's top left.
    public struct Contact: Sendable {
        public let id: Int
        public let normalized: CGPoint

        /// Global AppKit coordinates, origin at the bottom left of the main screen.
        public func screenPoint(in frame: CGRect) -> CGPoint {
            CGPoint(x: frame.minX + normalized.x * frame.width,
                    y: frame.maxY - normalized.y * frame.height)
        }
    }

    /// Full set of current touches. Empty is a valid all-up report.
    /// nil means invalid input; cancel any local gestures rather than holding stale touches.
    public static func decode(_ report: UnsafeBufferPointer<UInt8>) -> [Contact]? {
        guard report.count == reportSize, UInt32(report[0]) == reportID else { return nil }
        let count = Int(report[reportSize - 1])
        guard count <= maxContacts else { return nil }
        func axis(_ i: Int) -> CGFloat? {
            let value = Int(report[i]) | (Int(report[i+1]) << 8)
            guard value <= logicalMax / reportDivisor else { return nil }
            return CGFloat(value * reportDivisor) / CGFloat(logicalMax)
        }
        var result = [Contact]()
        result.reserveCapacity(count)
        var seen: UInt32 = 0
        for slot in 0..<count {
            let i = 1 + stride * slot
            let flags = report[i]
            let id = Int(report[i+1])
            guard (1...29).contains(id), seen & (1 << id) == 0 else { return nil }
            seen |= 1 << id
            guard flags & 1 != 0 else { continue }
            guard let x = axis(i+2), let y = axis(i+4) else { return nil }
            result.append(Contact(id: id, normalized: CGPoint(x: x, y: y)))
        }
        return result
    }

    /// Works for offset windows, title bars, nested views, and flipped or unflipped NSView.
    /// Deliberately does not clamp to the view: moving a finger out must be observable.
    @MainActor public static func touches(_ report: UnsafeBufferPointer<UInt8>,
                                          in view: NSView) -> [Touch]? {
        guard let window = view.window, let screen = window.screen,
              screen.localizedName == displayName, screen.backingScaleFactor == CGFloat(reportDivisor),
              screen.frame.size == CGSize(width: 1440, height: 900),
              let contacts = decode(report) else { return nil }
        let frame = screen.frame
        return contacts.map { contact in
            let point = window.convertPoint(fromScreen: contact.screenPoint(in: frame))
            return Touch(id: contact.id, location: view.convert(point, from: nil))
        }
    }
}
