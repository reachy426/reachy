import SwiftUI

extension HaloBrush {
    func optics(_ style: HaloStyle) {
        switch style {
        case .corona:
            let rim = 1.42 + energy * 0.18
            line(ring(rim), width: 0.038, alpha: 0.48, glow: true)
            for i in 0..<38 {
                let a = Double(i) * turn / 38
                let flicker = 0.38 + 0.27 * sin(a * 5 - t * 1.61) + 0.24 * seed(i)
                let length = 0.15 + flicker * (0.74 + 0.84 * impact)
                let ray = trace(6) { p in polar(rim + p * length, a + p * p * flicker * 0.25) }
                line(ray, width: i.isMultiple(of: 5) ? 0.05 : 0.02, alpha: flicker * 0.77)
            }
        case .diffraction:
            for i in 0..<7 {
                let j = Double(i), r = 1.12 + j * (0.138 + 0.055 * energy) + 0.10 * sin(t * 1.6 - j * 0.68)
                let color = tint.mix(with: .white, by: i.isMultiple(of: 2) ? 0.21 : 0)
                line(ring(r, aspect: 0.94, tilt: 0.22, x: -0.26, y: 0.14),
                     width: i == 2 ? 0.048 : 0.019, alpha: 0.55 - j * 0.051, glow: i == 2, color: color)
            }
        case .polarizer:
            let a = t * 0.64
            for i in 0..<6 {
                let j = Double(i), twist = a + j * .pi / 3
                let transmission = pow(cos(twist * 0.71 + a * 0.48), 2)
                let r = 1.82 + 0.19 * cos(j * 2.1) + 0.26 * impact
                line(ring(r, aspect: 0.83, tilt: 0.58, start: twist, span: 0.78),
                     width: 0.045 + 0.075 * transmission, alpha: 0.21 + 0.48 * transmission, glow: true)
                line(trace(1) { p in polar(r + p * 0.25, twist) }, width: 0.028, alpha: 0.42)
            }
        case .prism:
            for i in 0..<7 {
                let j = Double(i), a = -1.02 + j * 0.36 + 0.21 * sin(t * 0.82 + j * 0.79)
                let offset = 0.23 + energy * j * 0.056
                let inner = polar(0.70 + j * 0.12, a + 0.30)
                let tip = polar(2.21 + offset, a - 0.16)
                let base = polar(1.83 + offset, a + 0.38)
                let path = polygon([inner, tip, base])
                let reflection = tint.mix(with: .white, by: (i.isMultiple(of: 2) ? 0.33 : 0.08))
                fill(path, 0.14 + 0.06 * j / 7, color: reflection)
                line(trace(1) { p in point((1.03 + p * (1.15 + offset)) * cos(a), (1.03 + p * (1.15 + offset)) * sin(a)) },
                     width: 0.026, alpha: 0.51)
            }
        case .moire:
            let shift = 0.27 + 0.13 * sin(t * 0.61) + 0.14 * impact
            for i in 0..<9 {
                let r = 1.13 + Double(i) * 0.136
                line(ring(r, aspect: 0.75, tilt: 0.44, x: -shift, y: 0.16), width: 0.017, alpha: 0.28)
                line(ring(r, aspect: 0.74, tilt: -0.48 + 0.14 * sin(t * 0.89), x: shift, y: -0.16), width: 0.017, alpha: 0.30)
            }
        case .lensEcho:
            for i in 0..<3 {
                let signed = Double(i) - 1, drift = 0.46 + 0.16 * sin(t * 0.83) + 0.38 * energy
                let x = signed * drift, y = signed * (-0.35 + 0.13 * cos(t * 0.7))
                let r = 1.62 + 0.34 * signed
                let tilt = 0.46 + 0.19 * signed
                line(ring(r, aspect: 0.45, tilt: tilt, x: x, y: y), width: 0.039, alpha: 0.24 + 0.11 * Double(i))
                line(ring(r, aspect: 0.45, tilt: tilt, start: t * 0.41 + signed * 1.4, span: 1.03, x: x, y: y),
                     width: 0.063, alpha: 0.62, glow: true)
                bloom(point(x - r * 0.48, y - r * 0.41), 0.56, 0.31, 0.29)
            }
        default: break
        }
    }
}
