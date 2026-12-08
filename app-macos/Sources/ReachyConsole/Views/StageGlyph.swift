import SwiftUI

struct StageGlyph: View {
    let preset: ConsolePreferences.Mark
    let radius: CGFloat
    var level: Double = 0
    var time: TimeInterval = 0
    var pitch: Double = 0
    var accent: Double = 0

    var body: some View {
        Canvas { context, size in
            let center = CGPoint(x: size.width / 2, y: size.height / 2)
            let r = radius
            let ink = ConsolePalette.ink
            let cool = Color(hex: 0x83CCD9)
            let width = max(1.25, r * (0.026 + 0.018 * accent))
            let energy = level
            let tone = pitch * energy
            let pi = Double.pi
            func point(_ x: Double, _ y: Double) -> CGPoint {
                CGPoint(x: center.x + x * r, y: center.y + y * r)
            }
            func line(_ points: [CGPoint], closed: Bool = false) -> Path {
                Path { p in
                    p.addLines(points)
                    if closed { p.closeSubpath() }
                }
            }
            func trace(_ n: Int = 60, _ f: (Double) -> CGPoint) -> Path {
                line((0...n).map { f(Double($0) / Double(n)) })
            }
            func ellipse(_ x: Double, _ y: Double, _ rx: Double, _ ry: Double) -> Path {
                let p = point(x - rx, y - ry)
                return Path(ellipseIn: CGRect(origin: p, size: CGSize(width: rx * 2 * r, height: ry * 2 * r)))
            }
            func stroke(_ path: Path, _ value: Color? = nil, _ multiplier: Double = 1) {
                context.stroke(path, with: .color(value ?? ink),
                               style: StrokeStyle(lineWidth: width * multiplier, lineCap: .round, lineJoin: .round))
            }
            switch preset {
            case .circle:
                stroke(trace { t in
                    let a = t * 2 * pi
                    let rim = 0.9 + 0.10 * energy * sin(3 * a + time * 4)
                    return point(cos(a) * rim * (1 + tone * 0.18), sin(a) * rim * (1 - tone * 0.18))
                })
            case .fractured:
                for i in 0..<5 {
                    let angle = Double(i) * 2 * pi / 5
                    let gap = 0.045 + energy * (0.085 + 0.05 * sin(angle + time * 4))
                    let shift = (energy * 0.13 + accent * 0.16) * sin(angle * 2 + time * 3)
                    stroke(trace(18) { t in
                        let a = angle + gap + t * (2 * pi / 5 - 2 * gap)
                        return point(cos(a) * (0.87 + shift) + tone * 0.14, sin(a) * (0.87 + shift))
                    }, i.isMultiple(of: 2) ? ink : ink.opacity(0.65))
                }
            case .echo:
                for i in 0..<3 {
                    let k = Double(i)
                    let spread = 0.33 + k * (0.22 + energy * 0.085)
                    stroke(ellipse(tone * (k - 1) * 0.16, (k - 1) * accent * 0.14,
                                   spread, spread * (1 + tone * 0.25)), ink.opacity(1 - k * 0.25))
                }
            case .wave:
                stroke(trace { t in
                    let x = t * 2 - 1
                    let a = x * (2.1 + tone * 0.65) * pi + time * energy * 4
                    return point(x, sin(a) * (1 - x * x) * (0.14 + energy * 0.52 + accent * 0.17))
                })
            case .dots:
                for side in [-1.0, 1.0] {
                    let x = side * (0.27 + energy * 0.30)
                    let y = side * (tone * 0.31 + accent * 0.11)
                    let dot = 0.11 + energy * 0.14
                    context.fill(ellipse(x, y, dot, dot), with: .color(ink))
                    if accent > 0.08 {
                        stroke(ellipse(x, y, dot + 0.09, dot + 0.09), cool.opacity(accent * 0.8), 0.6)
                    }
                }
            case .ribbon:
                for layer in [-1.0, 0, 1] {
                    stroke(trace { t in
                        let a = t * 2 * pi
                        let x = sin(a) * (0.84 + energy * 0.16)
                        let y = sin(2 * a) * (0.25 + energy * 0.34) + x * tone * 0.34
                        return point(x, y + layer * (0.035 + accent * 0.10) * cos(a + time * energy * 3))
                    }, layer == 0 ? ink : cool.opacity(0.55), layer == 0 ? 1.1 : 0.62)
                }
            case .ink:
                for i in 0..<3 {
                    let k = Double(i)
                    stroke(trace { t in
                        let a = t * 2 * pi
                        let rim = 0.73 + k * 0.083 + (0.045 + energy * 0.12) * sin(7 * a + k * 2 + time * 2)
                        return point(cos(a) * rim, sin(a) * rim + tone * sin(a * 3) * 0.19)
                    }, ink.opacity([0.4, 1.0, 0.23][i]), [0.7, 1.8, 0.58][i])
                }
            case .orbit:
                for i in 0..<3 {
                    let k = Double(i)
                    let tilt = k * pi / 3 + tone * 0.7
                    stroke(trace { t in
                        let a = t * 2 * pi
                        let x = cos(a) * (0.91 + accent * 0.08)
                        let y = sin(a) * (0.26 + energy * 0.38)
                        return point(x * cos(tilt) - y * sin(tilt), x * sin(tilt) + y * cos(tilt))
                    }, i == 1 ? cool : ink.opacity(0.78), 0.78)
                }
            case .prism:
                let vertices = (0..<6).map { i in
                    let a = Double(i) * pi / 3 - pi / 2 + tone * 0.38
                    return point(cos(a) * (0.70 + energy * 0.28), sin(a) * (0.77 + accent * 0.19))
                }
                stroke(line(vertices, closed: true))
                let core = point(tone * 0.30, (energy - 0.5) * 0.40)
                for v in vertices { stroke(line([core, v]), cool.opacity(0.60), 0.68) }
            case .lattice:
                for i in -3...3 {
                    let k = Double(i)
                    stroke(trace(32) { t in
                        let x = 2 * t - 1
                        let y = k * (0.13 + energy * 0.073) + sin(x * 5 + k * 0.49 + time * 3) * (0.06 + 0.24 * energy)
                        return point(x * (0.78 + 0.13 * cos(k / 2)), y + x * tone * 0.32)
                    }, i == 0 ? ink : cool.opacity(0.56 - abs(k) * 0.07), i == 0 ? 1 : 0.7)
                }
            }
        }
    }
}
