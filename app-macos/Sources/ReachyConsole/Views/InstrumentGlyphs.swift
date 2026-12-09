import SwiftUI

nonisolated struct InstrumentGlyphs {
    let pen: GlyphBrush
    let drive: GlyphDrive
    let customizedAccent: Bool

    private var energy: Double { drive.energy }
    private var tone: Double { drive.tone }
    private var accent: Double { drive.accent }
    private var time: Double { drive.time }

    func draw(_ preset: ConsolePreferences.Mark) {
        switch preset {
        case .spectrum: spectrum()
        case .telegraph: telegraph()
        case .needle: needle()
        case .shutter: shutter()
        case .helix: helix()
        case .arcTree: arcTree()
        case .magnetic: magnetic()
        case .shuttle: shuttle()
        case .bellows: bellows()
        case .parallax: parallax()
        case .pixelFocus: pixelFocus()
        default: break
        }
    }

    private func spectrum() {
        for i in -4...4 {
            let x = Double(i) * 0.21
            let emphasis = abs(x - tone * 0.58)
            let jitter = 0.20 * sin(time * 8 + x * 11)
            let wave = (0.76 - 0.44 * abs(x)) * drive.tap(after: abs(x) * 0.096)
            let h = min(1.54, 0.24 + (0.98 - emphasis * 0.43 + jitter) * energy + accent * 0.31 + wave)
            pen.stroke(pen.poly([(x, 0.61), (x, 0.61 - h)]), i.isMultiple(of: 2) ? pen.ink : pen.cool, 1.75)
            pen.stroke(pen.poly([(x, 0.72), (x, 0.75)]), pen.ink.opacity(0.44), 0.54)
        }
    }

    private func telegraph() {
        let pattern = [0b101101, 0b111001, 0b011110, 0b101011]
        let cursor = drive.kickIndex.map { $0 % 6 }
        for (row, bits) in pattern.enumerated() {
            let lane = Double(row) - 1.5
            let offset = lane * tone * 0.14
            for column in 0..<6 where bits & (1 << column) != 0 {
                let x = (Double(column) - 2.5) * (0.23 + energy * 0.044) + offset
                let y = lane * (0.26 + accent * 0.045)
                let dash = 0.042 + (column.isMultiple(of: 2) ? 0.045 : 0.0)
                let flash = sin(time * 4 + Double(row * 2 + column)) * 0.5 + 0.5
                let live = column == cursor
                let ink = live || (customizedAccent && row == 1) ? pen.cool : pen.ink
                pen.stroke(pen.poly([(x - dash, y), (x + dash, y)]),
                           ink.opacity(live ? 1 : (cursor == nil ? 0.62 + energy * flash * 0.32 : 0.47)),
                           live ? 2.38 : 1.45 + accent * 0.64)
            }
        }
    }

    private func needle() {
        let origin = 0.55
        for i in -5...5 {
            let a = Double(i) * 0.19
            let step = i.isMultiple(of: 5) ? 0.14 : 0.075
            let x = sin(a), y = -cos(a)
            pen.stroke(pen.poly([(x * (1.02 - step), origin + y * (1.02 - step)), (x * 1.02, origin + y * 1.02)]),
                       pen.cool.opacity(0.58), 0.73)
        }
        let swing = 1.30 * drive.tap() - 0.28 * drive.tap(after: 0.05)
        let sweep = -0.78 + 1.50 * energy + 0.44 * tone + 0.13 * accent + swing
        pen.stroke(pen.poly([(0, origin), (sin(sweep) * 0.89, origin - cos(sweep) * 0.89)]), nil, 1.7)
        pen.fill(pen.ellipse(0, origin, 0.078, 0.078), pen.ink)
        pen.stroke(pen.poly([(-0.62, 0.76), (0.62, 0.76)]), pen.cool.opacity(0.48), 0.63)
    }

    private func shutter() {
        for i in 0..<6 {
            let close = drive.tap(after: Double(i) * 0.008)
            let aperture = 0.18 + energy * 0.29 + accent * 0.10 - 0.135 * close
            let a = Double(i) * .pi / 3 + tone * 0.50
            func at(_ theta: Double, _ r: Double) -> (Double, Double) { (cos(a + theta) * r, sin(a + theta) * r) }
            let blade = pen.poly([at(-0.11, 0.86), at(0.72, 0.87), at(0.98 + 0.37 * close, aperture + 0.22),
                                  at(0.42 + 0.43 * close, aperture), at(-0.04, aperture + 0.15)], closed: true)
            pen.fill(blade, (i.isMultiple(of: 2) ? pen.ink : pen.cool).opacity(0.38 + energy * 0.50))
        }
    }

    private func helix() {
        func strand(_ p: Double, _ side: Double) -> (Double, Double) {
            let turns = p * (2.05 + tone * 0.38) * .pi
            let torsion = drive.sway(after: p * 0.11) * 1.16 * sin(p * .pi)
            let x = side * (0.29 + energy * 0.31) * sin(turns + time * energy * 4 + torsion)
            return (x + (p - 0.5) * tone * 0.31, (p - 0.5) * (1.62 + accent * 0.25))
        }
        for i in 0...8 {
            let p = Double(i) / 8
            pen.stroke(pen.poly([strand(p, -1), strand(p, 1)]), pen.cool.opacity(0.42), 0.57)
        }
        for side in [-1.0, 1.0] {
            pen.stroke(pen.poly((0...40).map { strand(Double($0) / 40, side) }),
                       side < 0 ? pen.ink : pen.cool, 1.18)
        }
    }

    private func arcTree() {
        let root = (-0.84, 0.66), split = (-0.21, 0.11 - tone * 0.22)
        pen.stroke(pen.poly([root, (-0.47, 0.46), split]), nil, 1.7)
        for i in 0..<5 {
            let k = Double(i)
            let splitY = split.1 - 0.19 * k
            let reach = 0.19 + 0.15 * k + 0.19 * energy
            let spark = drive.tap(after: k * 0.026)
            let end = (reach + 0.17 * spark, splitY - 0.14 - accent * 0.23 + tone * 0.14 * k)
            let elbow = (split.0 + reach * 0.63, splitY + 0.11 * sin(k + time * energy * 8))
            pen.stroke(pen.poly([split, elbow, end]), i.isMultiple(of: 2) ? pen.cool : pen.ink, 0.7 + energy * 0.38 + spark * 0.72)
            let flare = max(accent, spark)
            if flare > 0.13 { pen.fill(pen.ellipse(end.0, end.1, 0.034 + 0.05 * spark, 0.034 + 0.05 * spark), pen.ink.opacity(flare)) }
        }
    }

    private func magnetic() {
        for i in 0..<32 {
            let k = Double(i)
            let a = k * 2.39996323 + time * energy * 0.18
            let distance = sqrt((k + 0.7) / 32) * (0.78 + energy * 0.17)
            let x = cos(a) * distance, y = sin(a) * distance * 0.77
            let flux = sin(a * 2) + tone * 2 + .pi * drive.sway(after: distance * 0.081) * cos(a * 2)
            let t = 0.034 + energy * 0.034 + accent * 0.022
            let ink = customizedAccent && i.isMultiple(of: 4) ? pen.cool : pen.ink
            pen.stroke(pen.poly([(x - t * cos(flux), y - t * sin(flux)), (x + t * cos(flux), y + t * sin(flux))]),
                       ink.opacity(0.34 + 0.57 * abs(sin(k + time * energy))), 0.84)
        }
    }

    private func shuttle() {
        func at(_ x: Double, _ rail: Double) -> (Double, Double) { (x, -0.58 * x + rail) }
        let spread = 0.24 + energy * 0.21
        for rail in [-spread, spread] {
            pen.stroke(pen.poly([at(-0.85, rail), at(0.85, rail)]), pen.cool.opacity(0.58), 0.8)
        }
        for end in [-0.85, 0.85] {
            pen.stroke(pen.poly([at(end, -spread), at(end, spread)]), pen.cool.opacity(0.5), 0.7)
        }
        let x = min(0.61, max(-0.61, 0.56 * tone + energy * 0.16 * sin(time * 6) + 0.46 * drive.sway()))
        let rail = spread * 0.72
        let carrier = pen.poly([at(x - 0.22, -rail), at(x + 0.22, -rail), at(x + 0.30, rail),
                                at(x - 0.35, rail)], closed: true)
        pen.fill(carrier, pen.ink.opacity(0.46 + accent * 0.36))
        pen.stroke(carrier)
    }

    private func bellows() {
        let compression = 0.074 * drive.tap()
        func folds(_ side: Double) -> [(Double, Double)] {
            (0..<9).map { i in
                let k = Double(i) - 4
                let width = 0.38 + 0.21 * abs(k / 4) + (i.isMultiple(of: 2) ? 0.1 : -0.05)
                let x = side * width * (1 + 0.41 * energy) + k * tone * 0.09
                let y = k * (0.18 - accent * 0.075) + side * 0.065 + (4 - k) * compression
                return (x, y)
            }
        }
        let left = folds(-1), right = folds(1)
        pen.fill(pen.poly(left + right.reversed(), closed: true), pen.cool.opacity(0.16 + energy * 0.20))
        pen.stroke(pen.poly(left))
        pen.stroke(pen.poly(right))
        for (i, pairs) in zip(left, right).enumerated() {
            pen.stroke(pen.poly([pairs.0, pairs.1]), i.isMultiple(of: 2) ? pen.ink : pen.cool.opacity(0.36), 0.75)
        }
    }

    private func parallax() {
        for i in (0..<3).reversed() {
            let k = Double(i)
            let d = (k - 1) * (0.22 + 0.16 * energy)
            let tx = d * (0.61 + tone * 0.83)
            let ty = -d * (0.48 + accent * 0.54)
            let w = 0.67 - 0.10 * k
            let h = (0.38 - k * 0.045) * (1 + energy * 0.22)
            let glass = pen.poly([(-w + tx, -h + ty), (w + tx, -h * 0.76 + ty),
                                  (w * 0.80 + tx, h + ty), (-w + tx, h * 0.55 + ty)], closed: true)
            pen.fill(glass, pen.cool.opacity(0.09 + accent * 0.09))
            pen.stroke(glass, (i == 0 ? pen.ink : pen.cool).opacity(0.88 - 0.21 * k))
        }
    }
}
