import Foundation

nonisolated enum StageCorner: String, CaseIterable {
    case lights, quick, settings

    /// AppKit bounds are bottom-left based; each zone covers the button and its approach.
    func zone(in bounds: CGRect) -> CGRect {
        let width = min(104, bounds.width / 2)
        let height = min(70, bounds.height / 2)
        return CGRect(x: self == .lights ? bounds.minX : bounds.maxX - width,
                      y: self == .settings ? bounds.minY : bounds.maxY - height,
                      width: width, height: height)
    }
}
