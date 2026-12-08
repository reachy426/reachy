import CoreGraphics
import Foundation

nonisolated struct GlassOptics: Equatable, Sendable {
    enum Backdrop: Equatable { case none, system, live }

    let amount: Double
    let reduceTransparency: Bool

    var paperOpacity: Double { reduceTransparency ? 1 : 1 - Self.percent(amount) }

    func backdrop(fullScreen: Bool, live: Bool, authorized: Bool) -> Backdrop {
        guard !fullScreen, paperOpacity < 1 else { return .none }
        return live && authorized ? .live : .system
    }

    static func percent(_ amount: Double) -> Double {
        guard amount.isFinite else { return 0 }
        return (min(1, max(0, amount)) * 100).rounded() / 100
    }
}

nonisolated struct GlassRegion: Equatable, Sendable {
    let displayID: CGDirectDisplayID
    let source: CGRect
    let destination: CGRect
    let displaySize: CGSize

    init?(windowSurface: CGRect, display: CGRect, displayID: CGDirectDisplayID) {
        let visible = windowSurface.intersection(display)
        guard !visible.isNull, visible.width > 1, visible.height > 1 else { return nil }
        self.displayID = displayID
        displaySize = display.size
        source = CGRect(x: visible.minX - display.minX, y: display.maxY - visible.maxY,
                        width: visible.width, height: visible.height)
        destination = visible.offsetBy(dx: -windowSurface.minX, dy: -windowSurface.minY)
    }

    func paddedSource(radius: Double) -> CGRect {
        source.insetBy(dx: -radius * 2, dy: -radius * 2).intersection(CGRect(origin: .zero, size: displaySize))
    }
}
