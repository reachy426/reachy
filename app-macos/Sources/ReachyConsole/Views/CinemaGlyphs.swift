import SwiftUI

/// Original instrument geometry, drawn without film assets.
nonisolated struct CinemaGlyphs {
    let pen: GlyphBrush
    let energy: Double
    let tone: Double
    let accent: Double
    let time: Double

    func draw(_ preset: ConsolePreferences.Mark) {
        switch preset {
        case .starGate: starGate()
        case .terrain: terrain()
        case .docking: docking()
        case .uplink: uplink()
        case .transfer: transfer()
        case .tomogram: tomogram()
        case .synapse: synapse()
        case .lunarRelay: lunarRelay()
        case .registry: registry()
        case .pixelFocus: pixelFocus()
        case .celCockpit: celCockpit()
        default: break
        }
    }

    private func starGate() {
        for i in 0..<6 {
            let p = 0.12 + Double(i) * 0.147
            let slide = tone * (0.26 - p * 0.16)
            let reach = p * (0.71 + 0.34 * energy)
            for side in [-1.0, 1] {
                pen.stroke(pen.poly([(slide + side * p, -reach), (slide + side * p * 0.77, reach)]),
                           i == 3 ? pen.cool : pen.ink.opacity(0.42 + p * 0.52), i == 3 ? 1.3 : 0.7)
            }
        }
        pen.fill(pen.ellipse(tone * 0.26, 0, 0.035 + accent * 0.025, 0.036), pen.cool)
    }

    private func terrain() {
        for row in 0..<5 {
            let n = Double(row)
            let points = (0...18).map { column in
                let x = Double(column) / 9 - 1
                let ridge = exp(-pow(x * 2.3 - tone, 2))
                let y = (n - 1.5) * 0.22 - ridge * (0.14 + 0.37 * energy)
                return pen.point(x * (0.69 + 0.055 * n), y + x * n * tone * 0.065)
            }
            pen.stroke(pen.line(points), row == 2 ? pen.cool : pen.ink.opacity(0.54), row == 2 ? 1.4 : 0.83)
        }
        pen.fill(pen.ellipse(tone * 0.36, -0.66 - energy * 0.10, 0.044, 0.044), pen.cool)
    }

    private func docking() {
        let spread = 0.80 - energy * 0.19
        for x in [-1.0, 1] {
            for y in [-1.0, 1] {
                pen.stroke(pen.poly([(x * 0.42, y * spread), (x * spread, y * spread), (x * spread, y * 0.42)]))
            }
        }
        let angle = Double.pi / 4 + tone * 0.68
        let vertices = (0..<4).map { i in
            let a = angle + Double(i) * .pi / 2
            let r = 0.24 + 0.17 * energy
            return pen.point(cos(a) * r, sin(a) * r)
        }
        pen.stroke(pen.line(vertices, closed: true), pen.cool, 1.45)
        pen.fill(pen.ellipse(0, 0, 0.036, 0.036), pen.ink)
    }

    private func uplink() {
        pen.stroke(pen.poly([(-0.46, 0.69), (-0.16, 0.69), (0, 0.03), (0.16, 0.69), (0.46, 0.69)]))
        let tilt = tone * 0.54 - 0.42
        func point(_ x: Double, _ y: Double) -> CGPoint {
            pen.point(x * cos(tilt) - y * sin(tilt), x * sin(tilt) + y * cos(tilt))
        }
        pen.stroke(pen.line((-9...9).map { i in
            let x = Double(i) * 0.081
            return point(x, -0.12 + (1 - x * x) * (0.22 + 0.18 * energy))
        }), pen.ink, 1.5)
        for i in 0..<3 {
            let d = Double(i)
            let x = (0.20 + d * 0.112) * (1 + 0.22 * energy)
            let y = -0.30 - d * 0.19
            pen.stroke(pen.line([point(-x, y + 0.04), point(0, y), point(x, y + 0.04)]),
                       pen.cool.opacity(1 - d * 0.23), 1 + accent * 0.24)
        }
    }

    private func transfer() {
        let lift = 0.30 + energy * 0.40
        let orbit = (-12...12).map { i in
            let x = Double(i) * 0.07
            return pen.point(x, lift * (2 * x * x - 1) + x * tone * 0.45)
        }
        pen.stroke(pen.line(orbit), pen.cool, 1.25)
        for i in -5...5 {
            let x = Double(i) * 0.155
            pen.stroke(pen.poly([(x, 0.46), (x, i.isMultiple(of: 5) ? 0.68 : 0.56)]), pen.ink.opacity(0.72))
        }
        pen.stroke(pen.poly([(-0.59, 0.19), (-0.44, 0.05), (-0.29, 0.19)]))
        pen.stroke(pen.poly([(0.27, 0.19), (0.42, 0.05), (0.57, 0.19)]))
        pen.fill(pen.ellipse(tone * 0.32, -lift + 0.025, 0.038, 0.038), pen.cool)
    }

    private func tomogram() {
        for i in -2...2 {
            let k = Double(i)
            let weight = 0.70 - abs(k) * 0.08 + energy * 0.08
            let y = k * 0.235
            pen.stroke(pen.poly([(-weight, y), (-weight * 0.57, y - 0.13), (tone * 0.25, y - 0.16),
                                 (weight * 0.58, y - 0.13), (weight, y), (0.12 * tone, y + 0.13)], closed: true),
                       pen.ink.opacity(0.78 - abs(k) * 0.11), 0.8)
        }
        let scan = tone * 0.55 + sin(time * 2) * energy * 0.16
        pen.stroke(pen.poly([(scan, -0.80), (scan, 0.72)]), pen.cool, 1.35)
        pen.fill(pen.ellipse(scan, -0.10, 0.06 + accent * 0.035, 0.06), pen.cool)
    }

    private func synapse() {
        let a = 0.38 + energy * 0.20
        let nodes = [(-0.73, 0.16), (-0.42, -a), (tone * 0.41, 0.20), (0.55, -0.42), (0.76, 0.32), (0.12, a)]
        for (start, end) in [(0, 1), (0, 2), (1, 3), (1, 2), (2, 3), (2, 5), (3, 4), (4, 5)] {
            pen.stroke(pen.poly([nodes[start], nodes[end]]), start == 2 ? pen.cool : pen.ink.opacity(0.55), 0.72)
        }
        for (i, node) in nodes.enumerated() {
            let radius = i == 2 ? 0.078 + accent * 0.055 : 0.041
            pen.fill(pen.ellipse(node.0, node.1, radius, radius), i == 2 ? pen.cool : pen.ink)
        }
    }

    private func lunarRelay() {
        let travel = energy * 0.28
        for side in [-1.0, 1] {
            let x = side * (0.49 + travel)
            let y = side * tone * 0.30
            pen.stroke(pen.poly([(x - 0.19, y - 0.43), (x + 0.19, y - 0.43),
                                 (x + 0.19, y + 0.43), (x - 0.19, y + 0.43)], closed: true))
            for i in -1...1 {
                let slot = y + Double(i) * 0.21
                pen.stroke(pen.poly([(x - 0.10, slot), (x + 0.10, slot)]), i == 0 ? pen.cool : pen.ink.opacity(0.57), 1.3)
            }
        }
        pen.stroke(pen.poly([(-0.28 - travel, -tone * 0.30), (-0.1, -0.12), (0.1, 0.12), (0.28 + travel, tone * 0.30)]), pen.cool)
    }

    private func registry() {
        for i in 0..<11 {
            let x = Double(i - 5) * 0.149
            let step = Double((i * 5) % 7) / 7
            let h = 0.27 + step * 0.27 + energy * (0.21 - x * x * 0.19)
            pen.stroke(pen.poly([(x, -h + x * tone * 0.45), (x, h * 0.66 + x * tone * 0.45)]),
                       (4...6).contains(i) ? pen.cool : pen.ink, i.isMultiple(of: 3) ? 1.9 : 0.65)
        }
        pen.stroke(pen.poly([(-0.76, 0.62), (0.76, 0.62)]), pen.ink.opacity(0.55), 0.7)
    }
}
