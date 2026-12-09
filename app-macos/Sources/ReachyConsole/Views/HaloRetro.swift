import SwiftUI

extension HaloBrush {
    func retro(_ style: HaloStyle) {
        switch style {
        case .phosphor:
            for i in (0..<7).reversed() {
                let j = Double(i), past = t - j * (0.041 + 0.016 * impact)
                let a = past * 0.82
                let stroke = trace { p in
                    let angle = a + p * 3.84
                    let r = 1.66 + 0.18 * cos(angle * 3.1) + 0.25 * energy
                    return polar(r + j * 0.05, angle)
                }
                line(stroke, width: 0.057 - j * 0.005, alpha: 0.69 * exp(-j * 0.35), glow: i == 0)
            }
        case .tape:
            for i in 0..<9 {
                let j = Double(i), y = j * 0.36 - 1.46 + 0.16 * sin(t * 0.73 + j)
                let slip = sin(t * 1.4 + j * 1.46) * (0.24 + impact * 0.62)
                let size = sqrt(max(0.5, 4.75 - y * y))
                let data = trace(24) { p in point((p * 2 - 1) * size + slip, y + 0.065 * sin(p * 13 + j + t * 2)) }
                line(data, width: i.isMultiple(of: 4) ? 0.087 : 0.026, alpha: 0.25 + 0.30 * seed(i), glow: true)
            }
        case .dotMatrix, .dither:
            let isDither = style == .dither
            let pitch = isDither ? 0.19 : 0.27
            let span = isDither ? 12 : 8
            var layers = [Path(), Path(), Path()]
            for row in -span...span {
                for col in -span...span {
                    let x = Double(col) * pitch, y = Double(row) * pitch, r = hypot(x, y)
                    guard r > 0.60, r < 2.43 else { continue }
                    let wave: Double = isDither
                        ? 0.5 + 0.5 * cos((r - 1.62 - energy * 0.30) * 4.5 + t * 1.65)
                        : 0.5 + 0.5 * sin(x * 4.4 + y * 2.7 - t * 2.8)
                    let threshold = isDither ? Double((col & 1) * 2 + (row & 1)) * 0.18 : 0.23
                    guard wave > threshold else { continue }
                    let depth = min(2, Int(wave * 2.9))
                    let width = isDither ? pitch * 0.78 : 0.071 + 0.032 * impact
                    let box = rect(point(x, y), width: width, height: width)
                    if isDither { layers[depth].addRect(box) }
                    else { layers[depth].addEllipse(in: box) }
                }
            }
            for i in layers.indices { fill(layers[i], 0.12 + Double(i) * 0.20) }
        case .neon:
            let crawl = t * 0.58
            for i in 0..<8 {
                let angle = Double(i) * turn / 8 - .pi / 8
                let r = i.isMultiple(of: 2) ? 2.02 : 1.80
                let alpha = 0.27 + pow(0.5 + 0.5 * cos(angle * 1.2 - crawl), 4) * (0.42 + impact * 0.18)
                var path = Path()
                path.addLines([polar(r - 0.36, angle - 0.33), polar(r, angle), polar(r - 0.27, angle + 0.29)])
                line(path, width: 0.062, alpha: alpha, glow: true)
                dot(polar(r, angle), 0.092, alpha)
            }
        case .scope:
            let sweep = phase(t * 0.46 + 0.54)
            for i in 0..<4 {
                let j = Double(i), level = (j - 1.5) * 0.47
                let signal = trace(56) { p in
                    let x = -2.40 + p * 4.8
                    let envelope = 0.48 + 0.52 * cos(p * .pi) * cos(p * .pi)
                    let y = level + envelope * (0.16 + impact * 0.41 + energy * 0.13) * sin(p * 21 - t * (2.5 + j * 0.29) + j)
                    return point(x, y)
                }
                line(signal, width: i == 1 ? 0.040 : 0.019, alpha: i == 1 ? 0.71 : 0.30, glow: i == 1)
            }
            let x = -2.4 + sweep * 4.8
            line(trace(1) { p in point(x, -1.12 + 2.24 * p) }, width: 0.034, alpha: sin(sweep * .pi) * 0.36)
        default: break
        }
    }
}
