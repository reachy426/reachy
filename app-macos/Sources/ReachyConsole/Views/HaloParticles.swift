import SwiftUI

extension HaloBrush {
    func particles(_ style: HaloStyle) {
        switch style {
        case .satellites:
            for i in 0..<3 {
                let j = Double(i), tilt = j * 1.04 - 0.52, a = t * (0.53 + j * 0.24) + j * 2.17
                let r = 1.68 + 0.23 * j + 0.24 * energy
                line(ring(r, aspect: 0.39, tilt: tilt), width: 0.018, alpha: 0.25)
                line(ring(r, aspect: 0.39, tilt: tilt, start: a - 0.95, span: 0.95), width: 0.05, alpha: 0.67, glow: true)
                let x = r * cos(a), y = r * 0.39 * sin(a)
                let p = point(x * cos(tilt) - y * sin(tilt), x * sin(tilt) + y * cos(tilt))
                bloom(p, 0.26, 0.26, 0.53 + 0.23 * impact)
                dot(p, 0.13, 0.92)
            }
        case .comet:
            let a = t * 0.92 + 0.64 * sin(t * 0.43)
            for i in (0..<29).reversed() {
                let p = Double(i) / 28, angle = a - p * (1.52 + impact * 0.48)
                let r = 1.72 + 0.44 * sin(angle - 0.5) + p * 0.62
                let spot = polar(r, angle)
                let size = 0.06 + 0.25 * (1 - p)
                bloom(spot, size * 2.2, size, pow(1 - p, 1.65) * 0.63)
                if i.isMultiple(of: 3) { dot(spot, size * 0.49, (1 - p) * 0.79) }
            }
        case .meteors:
            for i in 0..<12 {
                let p = phase(t * (0.18 + seed(i) * 0.17) + seed(i + 3))
                let x = 2.7 * seed(i + 7) - 3.24 + 4.12 * p, y = -2.18 + 4.19 * p
                let edge = min(1, max(0, (2.72 - max(abs(x), abs(y))) / 0.44))
                guard edge > 0 else { continue }
                let a = sin(.pi * p) * edge * (0.56 + 0.28 * impact)
                let length = min(0.34 + seed(i + 11) * 0.64 + 0.44 * impact, x + 2.79, (y + 2.79) / 0.75)
                for segment in 0..<3 {
                    let d = Double(segment) / 3
                    let path = trace(1) { s in point(x - length * (s / 3 + d), y - length * 0.75 * (s / 3 + d)) }
                    line(path, width: 0.045 - d * 0.022, alpha: a * (1 - d), glow: segment == 0)
                }
                dot(point(x, y), 0.08, a)
            }
        case .fireflies:
            for i in 0..<27 {
                let j = Double(i), a = j * 2.40 + 0.32 * sin(t * 0.73 + j)
                let r = 1.08 + seed(i) * 1.06 + energy * 0.44 * cos(t * 1.7 + j * 0.46)
                let glimmer = 0.25 + 0.75 * pow(0.5 + 0.5 * sin(t * (0.80 + seed(i) * 0.85) + j), 2)
                let p = polar(r, a), size = 0.055 + seed(i + 4) * 0.09
                if i.isMultiple(of: 3) { bloom(p, size * 2.6, size * 2.6, glimmer * 0.41) }
                dot(p, size, glimmer * 0.83)
            }
        case .magnetic:
            for i in 0..<8 {
                let j = Double(i), side = i.isMultiple(of: 2) ? 1.0 : -1.0
                func p(_ u: Double) -> CGPoint {
                    point(side * sin(.pi * u) * (0.76 + j * 0.22), (2 * u - 1) * (1.52 + 0.30 * impact))
                }
                line(trace(26, p), width: 0.022, alpha: 0.29)
                for n in 0..<3 {
                    let u = phase(t * side * (0.35 + 0.22 * energy) + Double(n) / 3 + j * 0.13)
                    dot(p(u), 0.079 + 0.039 * impact, 0.56 + 0.26 * sin(u * .pi))
                }
            }
        case .nebula:
            let collapse = 0.55 + 0.33 * cos(t * 1.38) - 0.22 * impact
            for arm in 0..<3 {
                for i in 0..<16 {
                    let p = Double(i) / 16, a = Double(arm) * turn / 3 + p * 2.50 + t * 0.33
                    let r = 0.44 + p * (1.21 + collapse)
                    let q = polar(r, a + seed(i + arm) * 0.23)
                    if i.isMultiple(of: 3) { bloom(q, 0.36 + p * 0.20, 0.29, 0.20 + 0.09 * impact) }
                    dot(q, 0.056 + 0.071 * seed(i), (1 - p * 0.72) * 0.68)
                }
            }
        default: break
        }
    }
}
