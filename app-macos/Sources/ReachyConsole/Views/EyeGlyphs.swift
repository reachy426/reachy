import SwiftUI

nonisolated struct EyeGlyphs {
    let pen: GlyphBrush
    let drive: GlyphDrive

    private var gaze: Double { 0.17 * drive.tone + 0.046 * drive.wave(6.2) }

    func draw(_ preset: ConsolePreferences.Mark) {
        switch preset {
        case .almondEye:
            let open = drive.lid()
            let top = (0.22 + 0.11 * drive.energy) * open
            lash(-0.76, 0.76, -top, color: pen.ink, weight: 1.32)
            lash(-0.69, 0.72, top * 0.61, color: pen.ink.opacity(0.52))
            pupil(gaze, 0, 0.125, 0.12 * open)
        case .catEye:
            let open = drive.lid(0.24)
            let top = (0.22 + 0.08 * drive.energy) * open
            let corners = [(-0.72, -0.04), (-0.39, -top), (0.33, -top * 0.82),
                           (0.75, -0.13), (0.31, top * 0.79), (-0.37, top * 0.54)]
            pen.stroke(pen.poly(corners, closed: true), pen.ink.opacity(0.9), 0.9)
            let x = gaze + 0.10, width = (0.04 + 0.11 * (1 - drive.energy)) * open
            pen.fill(pen.poly([(x, -top), (x + width, 0), (x, top * 0.70), (x - width, 0)], closed: true), pen.cool)
        case .irisEye:
            let open = 0.20 + 0.80 * drive.lid(0.40)
            let turn = drive.wave(6.1) * 0.24 + drive.tone * 0.4 + drive.sway() * 0.23
            for index in 0..<5 {
                let a = 2 * .pi * Double(index) / 5 + turn
                let point = polar(0.38, a)
                let corner = polar(0.34, a + 0.42)
                let inner = polar(0.14 * open, a + 0.85)
                pen.fill(pen.poly([point, corner, inner, polar(0.24, a + 0.49)], closed: true),
                         index == 1 ? pen.cool : pen.ink.opacity(index == 4 ? 0.52 : 0.86))
            }
            pupil(gaze * 0.27, 0, 0.052, 0.052 * open)
        case .scanEye:
            // Two sheets slide independently over one square of light, like a paper shutter.
            let open = drive.lid(0.6)
            let y = (0.07 + drive.energy * 0.10) * open
            pen.fill(pen.poly([(-0.68, -0.31), (0.23, -0.31), (0.46, -y), (-0.54, -y)], closed: true), pen.ink)
            pen.fill(pen.poly([(-0.47, y), (0.53, y), (0.68, 0.31), (-0.25, 0.31)], closed: true), pen.ink.opacity(0.58))
            pupil(gaze - 0.06, 0, 0.085 * open, 0.074 * open)
        case .radarEye:
            let open = drive.lid(0.32)
            let x = 0.21 + gaze * 1.25 + 0.16 * drive.sway()
            lash(-0.77, x + 0.12, -0.24 * open - 0.02, color: pen.ink.opacity(0.66), weight: 1.57)
            let tip = x + 0.32 * open
            pen.stroke(pen.poly([(x + 0.11, 0.12 * open), (tip, 0.044), (tip + 0.11, -0.035)]), pen.cool, 1.2)
            pupil(x, -0.011, 0.075, 0.095 * open)
        case .dotEye:
            let frame = drive.pixelLid(0.12)
            let rows: [UInt16] = frame == 2 ? [56, 198, 257, 198, 56]
                : frame == 1 ? [0, 124, 259, 124, 0] : [0, 0, 254, 0, 0]
            GlyphPixels.draw(pen, columns: 9, rows: 5, step: 0.115) { x, y in
                if y == 0 && x == Int((gaze * 6).rounded()) { return .accent }
                return rows[y + 2] & (1 << (x + 4)) != 0 ? .ink : .blank
            }
        case .crescentEye:
            let open = drive.lid(0.10)
            let rise = 0.23 + 0.08 * drive.energy
            let y = rise * open
            let path = Path { path in
                path.move(to: pen.point(-0.65, 0.12))
                path.addQuadCurve(to: pen.point(0.66, 0.05), control: pen.point(-0.03, -y * 2.2))
                path.addQuadCurve(to: pen.point(-0.65, 0.12), control: pen.point(0.05, -y * 1.18 + 0.10))
                path.closeSubpath()
            }
            pen.fill(path, pen.ink)
            pen.stroke(pen.poly([(0.39, -0.14 - y * 0.28), (0.48, -0.18 - y * 0.26)]), pen.cool, 1.2)
        case .facetEye:
            // A dry ink rubbing: the eyelid occludes grains, it doesn't stretch them.
            let open = drive.lid(0.43)
            for i in 0..<13 {
                let n = Double(i)
                let x = (n - 6.0) * 0.093
                let top = -0.21 + x * x * 0.58 + 0.027 * sin(n * 9)
                for j in 0..<5 {
                    let y = top + Double(j) * 0.089
                    guard y <= top + open * 0.37 && (i * 7 + j * 11) % 13 != 1 else { continue }
                    if abs(x - gaze) < 0.115 && y > -0.082 && y < 0.11 { continue }
                    let dot = 0.022 + 0.013 * sin(n * 0.7 + Double(j))
                    pen.fill(pen.ellipse(x, y, dot, dot * 0.85), j == 1 ? pen.cool : pen.ink)
                }
            }
        case .lensEye:
            let x = gaze * 1.4 + 0.075 * drive.wave(3.1) + 0.17 * drive.sway()
            let open = drive.lid(0.49)
            for side in [-1.0, 1.0] {
                let edge = side * 0.67
                pen.stroke(pen.poly([(edge - side * 0.15, -0.26), (edge, -0.26),
                                     (edge, 0.26), (edge - side * 0.15, 0.26)]), pen.ink.opacity(0.70))
            }
            pen.stroke(pen.ellipse(x, 0, 0.28 - drive.energy * 0.08, max(0.028, 0.29 * open)), pen.ink, 1.3)
            pupil(x + 0.045, -0.04 * open, 0.070, 0.065 * open)
        case .eyePinhole:
            let open = drive.lid(0.28)
            let turn = drive.wave(5.8) * 0.19
            for i in 0..<3 {
                let a = Double(i) * 2 * .pi / 3 + turn - .pi / 2
                let outer = polar(0.48, a)
                let inner = polar(0.15 + 0.14 * open, a + 0.18)
                pen.stroke(pen.poly([outer, inner]), i == 1 ? pen.cool : pen.ink, 1.1)
            }
            pupil(gaze * 0.35, 0, 0.047 + drive.accent * 0.023, 0.051 * open)
        default: break
        }
    }

    private func pupil(_ x: Double, _ y: Double, _ width: Double, _ height: Double) {
        guard height > 0.011 && width > 0.011 else { return }
        pen.fill(pen.ellipse(x, y, width, height), pen.cool)
    }

    private func lash(_ left: Double, _ right: Double, _ height: Double, color: Color, weight: Double = 1) {
        let path = Path { path in
            path.move(to: pen.point(left, 0.02))
            path.addQuadCurve(to: pen.point(right, 0), control: pen.point((left + right) * 0.49, 1.82 * height))
        }
        pen.stroke(path, color, weight)
    }

    private func polar(_ r: Double, _ a: Double) -> (Double, Double) { (r * cos(a), r * sin(a)) }
}
