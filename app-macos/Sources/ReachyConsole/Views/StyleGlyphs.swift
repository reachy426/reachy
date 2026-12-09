import SwiftUI

extension InstrumentGlyphs {
    /// The grid stays put while the focal stripe steps across the raster.
    nonisolated func pixelFocus() {
        let energy = drive.energy
        let shift = drive.tone * 0.18
        let spread = 0.30 + energy * 0.35
        let scan = drive.kickIndex.map { [-3, -1, 1, 3, 1, -1][$0 % 6] }
        for row in -3...3 {
            for column in -4...4 {
                let x = Double(column) * 0.18
                let y = Double(row) * 0.18
                let distance = hypot(x - shift, y * (1 - energy * 0.18))
                let intensity = max(0, 1 - distance / (0.40 + spread))
                let selected = scan.map { column == $0 && abs(row) < 3 } ?? (abs(distance - spread) < 0.10)
                let r = 0.025 + intensity * 0.029 + (selected && scan != nil ? 0.043 : 0)
                pen.fill(pen.ellipse(x, y, r, r), selected ? pen.cool : pen.ink.opacity(0.27 + intensity * 0.65))
            }
        }
        let contour = Path(roundedRect: CGRect(origin: pen.point(-0.92, -0.72),
                                               size: CGSize(width: pen.radius * 1.84, height: pen.radius * 1.44)),
                           cornerRadius: pen.radius * (0.29 + 0.18 * energy))
        pen.stroke(contour, pen.ink.opacity(0.39), 0.85)
    }
}

extension CinemaGlyphs {
    /// An '80s cel-animation instrument: a banked attitude tape and two block gauges.
    nonisolated func celCockpit() {
        for side in [-1.0, 1] {
            pen.stroke(pen.poly([(side * 0.27, -0.55), (side * 0.68, -0.55),
                                 (side * 0.89, -0.28), (side * 0.89, 0.31), (side * 0.66, 0.54)]),
                       pen.ink, 1.1)
            for i in 0..<5 {
                let k = Double(i)
                let y = 0.36 - k * 0.15
                let end = 0.79 - k * 0.043
                let start = end - 0.20 - energy * 0.055
                let bright = k < 2 + energy * 3
                pen.stroke(pen.poly([(side * start, y), (side * end, y)]),
                           bright ? pen.cool : pen.ink.opacity(0.25), 1.95)
            }
        }
        let bank = tone * 0.53
        let dip = energy * 0.17 - 0.04
        pen.stroke(pen.poly([(-0.43, dip - bank), (-0.16, dip - bank * 0.37), (0, dip + 0.105),
                             (0.16, dip + bank * 0.37), (0.43, dip + bank)]), pen.cool, 1.55)
        pen.stroke(pen.poly([(-0.25, 0.63), (0, 0.70), (0.25, 0.63)]), pen.ink.opacity(0.74))
    }
}
