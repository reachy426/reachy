import CoreGraphics
import Foundation

nonisolated struct GlassOptics: Equatable, Sendable {
    enum Mode: Equatable { case solid, clear, tinted, capture, system }

    let blur: Double
    let transparency: Double
    let tint: UInt32
    let captureEnabled: Bool
    let reduceTransparency: Bool

    init(blur: Double, transparency: Double, tint: UInt32, captureEnabled: Bool, reduceTransparency: Bool) {
        self.blur = min(1, max(0, blur))
        self.transparency = min(1, max(0, transparency))
        self.tint = tint
        self.captureEnabled = captureEnabled
        self.reduceTransparency = reduceTransparency
    }

    func mode(authorized: Bool) -> Mode {
        if reduceTransparency || transparency == 0 { return .solid }
        if transparency == 1 { return .clear }
        if blur == 0 { return .tinted }
        return authorized && captureEnabled ? .capture : .system
    }

    var tintAmount: Double { reduceTransparency ? 1 : 1 - transparency }
    var radiusInPoints: Double { blur * 80 * min(1, (1 - transparency) / 0.20) }
    var channels: SIMD3<Double> {
        SIMD3(Double(tint >> 16 & 255), Double(tint >> 8 & 255), Double(tint & 255)) / 255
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
