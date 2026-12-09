import SwiftUI

/// A low-resolution sprite, rebuilt from the current exposure rather than interpolated.
nonisolated enum GlyphPixels {
    enum Cell: Int { case blank, ghost, ink, accent }

    static func draw(_ pen: GlyphBrush, columns: Int, rows: Int, step: Double,
                     cell: (_ x: Int, _ y: Int) -> Cell) {
        var paths = Array(repeating: Path(), count: Cell.accent.rawValue + 1)
        let side = step * pen.radius
        for y in -(rows / 2)...(rows / 2) {
            for x in -(columns / 2)...(columns / 2) {
                let value = cell(x, y)
                guard value != .blank else { continue }
                let p = pen.point(step * (Double(x) - 0.5), step * (Double(y) - 0.5))
                paths[value.rawValue].addRect(CGRect(origin: p, size: CGSize(width: side, height: side)))
            }
        }
        pen.fill(paths[Cell.ghost.rawValue], pen.ink.opacity(0.34))
        pen.fill(paths[Cell.ink.rawValue], pen.ink)
        pen.fill(paths[Cell.accent.rawValue], pen.cool)
    }
}
