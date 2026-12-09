import SwiftUI

extension HaloBrush {
    func fluid(_ style: HaloStyle) {
        switch style {
        case .inkBloom:
            for i in 0..<7 {
                let j = Double(i), p = phase(t * 0.16 + j / 7 + 0.12)
                let a = 0.87 * j + 0.34 * sin(t * 0.51 + j)
                let r = 0.48 + p * (1.27 + 0.48 * energy)
                let fade = (1 - p) * min(1, p * 8)
                bloom(polar(r, a), 0.52 + p * 0.86, 0.43 + p * 0.67, fade * (0.39 + energy * 0.19))
                if i.isMultiple(of: 2) { bloom(polar(r * 0.83, a - 0.24), 0.38, 0.49, fade * 0.22) }
            }
        case .magma:
            for i in 0..<5 {
                let j = Double(i), a = j * turn / 5 + sin(t * 0.7 + j) * 0.25
                let swell = 0.5 + 0.5 * sin(t * (0.92 + j * 0.18) + j * 1.5)
                let r = 0.93 + 0.53 * swell + 0.37 * energy
                bloom(polar(r, a), 1.11 + 0.26 * swell, 0.68 + 0.24 * swell, 0.30 + 0.33 * swell)
                dot(polar(r * 1.24, a + 0.13), 0.06 + impact * 0.07, 0.40 * swell)
            }
        case .mercury:
            let gap = 0.76 + 0.62 * sin(t * 1.6 + 0.4) + 0.26 * impact
            let dy = 0.36 * cos(t * 1.12)
            bloom(point(-gap, dy), 1.15, 0.66, 0.58)
            bloom(point(gap, -dy), 1.02, 0.71, 0.49)
            let bridge = trace(30) { p in point(gap * (2 * p - 1), dy * cos(.pi * p) + 0.15 * sin(turn * p)) }
            line(bridge, width: max(0.025, 0.22 - gap * 0.11), alpha: 0.64 - gap * 0.28, glow: true)
            line(ring(0.58, aspect: 0.58, tilt: 0.24, start: 3.28, span: 1.06, x: -gap, y: dy),
                 width: 0.024, alpha: 0.43)
        case .foam:
            for i in 0..<19 {
                let p = phase(t * (0.13 + seed(i + 2) * 0.08) + seed(i))
                let x = (i.isMultiple(of: 2) ? -1.0 : 1.0) * (0.85 + 1.08 * seed(i + 4))
                    + sin(p * turn + Double(i)) * 0.19
                let y = 2.10 - 4.12 * p
                let a = sin(.pi * p) * (0.41 + 0.22 * energy)
                let r = 0.044 + p * (0.16 + 0.07 * energy) + seed(i + 8) * 0.13
                line(ring(r, aspect: 0.92, x: x, y: y), width: 0.023, alpha: a)
                dot(point(x - r * 0.42, y - r * 0.56), r * 0.31, a * 0.82)
            }
        case .wavefront:
            for i in 0..<5 {
                let p = phase(t * 0.37 + Double(i) * 0.2 + 0.11)
                let a = Double(i) * 0.88 - t * 0.38
                let wave = trace { u in
                    let angle = a + u * 2.96
                    return polar(1.10 + p * 1.28 + (0.12 + energy * 0.19) * sin(angle * 3 - t * 2.1), angle)
                }
                line(wave, width: 0.035 + 0.13 * (1 - p), alpha: sin(p * .pi) * 0.66, glow: true)
            }
        case .counterflow:
            for i in 0..<8 {
                let j = Double(i), side = i.isMultiple(of: 2) ? 1.0 : -1.0
                let path = trace { p in
                    let x = side * (2.55 - p * (3.8 + 0.33 * energy))
                    let tail = sin(p * .pi) * sin(4.1 * p - t * 1.7 + j * 0.39)
                    return point(x, side * (0.82 + 0.42 * tail + j * 0.14 - 0.63 * p))
                }
                line(path, width: 0.033 + 0.026 * energy, alpha: 0.34 + 0.13 * sin(t * 2.64 + j * 1.82), glow: true)
            }
        default: break
        }
    }
}
