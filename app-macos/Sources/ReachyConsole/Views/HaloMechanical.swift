import SwiftUI

extension HaloBrush {
    func mechanical(_ style: HaloStyle) {
        switch style {
        case .gyro:
            for i in 0..<3 {
                let j = Double(i), speed = i.isMultiple(of: 2) ? 0.54 + energy * 0.24 : -0.67
                let tilt = j * 1.05 + t * speed
                let pitch = 0.31 + 0.36 * (0.5 + 0.5 * sin(t * speed + j * 1.55))
                let r = 1.46 + 0.27 * j
                line(ring(r, aspect: pitch, tilt: tilt), width: 0.046, alpha: 0.28, glow: true)
                line(ring(r, aspect: pitch, tilt: tilt, start: j * 1.97, span: 1.12), width: 0.074, alpha: 0.64)
                dot(polar(r, tilt), 0.17, 0.61 + impact * 0.27)
            }
        case .ratchet:
            let n = 28, step = (Int(t * 1.6) + signal.steps) % n
            for i in 0..<n {
                let a = Double(i) * turn / Double(n), gap = (step + n - i) % n
                let r = 1.88 + (i.isMultiple(of: 4) ? 0.17 : 0)
                var tooth = Path()
                tooth.addLines([polar(1.62, a - 0.018), polar(r, a), polar(1.89, a + 0.058)])
                line(tooth, width: gap < 3 ? 0.069 : 0.029,
                     alpha: gap < 3 ? 0.89 - 0.19 * Double(gap) : 0.37, glow: gap == 0)
            }
            line(ring(1.44, start: Double(step) * turn / Double(n) - 0.48, span: 0.48), width: 0.052, alpha: 0.52)
        case .iris:
            let open = 0.98 + 0.24 * cos(t * 1.9) + energy * 0.37
            for i in 0..<9 {
                let a = Double(i) * turn / 9 + 0.25 * sin(t * 1.9)
                let blade = polygon([polar(2.14, a), polar(2.09, a + 0.59), polar(open, a + 0.90), polar(open + 0.25, a + 0.63)])
                fill(blade, 0.17 + 0.08 * seed(i))
                line(blade, width: 0.026, alpha: 0.46)
            }
        case .louvers:
            for i in 0..<11 {
                let j = Double(i), y = (j - 5) * 0.29, half = sqrt(4.46 - y * y)
                let turn = sin(t * 1.74 - j * 0.61)
                let height = 0.043 + 0.14 * (0.5 + 0.5 * turn) * (1 + 0.21 * energy)
                let slip = turn * (0.15 + 0.23 * impact)
                let blade = polygon([point(-half + slip, y), point(half + slip, y - 0.14),
                                     point(half - 0.16 + slip, y - 0.14 + height), point(-half + 0.20 + slip, y + height)])
                fill(blade, 0.29 + abs(turn) * 0.35)
            }
        case .spring:
            let pressure = 0.54 + 0.28 * sin(t * 2.15) + energy * 0.38
            for i in 0..<2 {
                let j = Double(i), side = i == 0 ? -1.0 : 1.0
                let coil = trace(90) { p in
                    let bend = 0.45 * sin(.pi * p)
                    let x = side * (1.24 + bend + (0.25 + 0.09 * pressure) * sin(p * 35 + t * 2.4 + j))
                    return point(x, (p * 2 - 1) * (1.99 - pressure * 0.66))
                }
                line(coil, width: 0.048, alpha: 0.67, glow: true)
            }
        case .flywheel:
            let cycle = phase(t * 0.48 + impact * 0.08)
            let angle = t * 0.58 + turn * (1 - pow(1 - cycle, 2.65))
            line(ring(1.94), width: 0.021, alpha: 0.31)
            for i in 0..<4 {
                let a = angle + Double(i) * turn / 4
                let length = i == 0 ? 1.16 : 0.63
                line(ring(1.94, start: a - length, span: length), width: i == 0 ? 0.14 : 0.091,
                     alpha: i == 0 ? 0.73 : 0.46, glow: i == 0)
                line(trace(1) { p in polar(1.09 + 0.80 * p, a) }, width: 0.036, alpha: 0.48)
                dot(polar(1.94, a), 0.14, 0.81)
            }
        default: break
        }
    }
}
