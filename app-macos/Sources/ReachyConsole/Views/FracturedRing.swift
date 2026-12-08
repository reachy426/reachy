import SwiftUI

struct FracturedRing: View {
    let radius: CGFloat
    let time: TimeInterval
    var glitch = false

    // An asymmetric loop; only the affected arc slips, rather than shaking the whole ring.
    static let duration: TimeInterval = 8.4
    private static let seams: [Double] = [-0.63, 0.54, 1.66, 2.96, 4.64, 2 * .pi - 0.63]
    private static let cues: [Double] = [0.10, 0.63, 0.35, 0.81, 0.47]

    var body: some View {
        Canvas { context, size in
            let center = CGPoint(x: size.width / 2, y: size.height / 2)
            let loop = time.truncatingRemainder(dividingBy: Self.duration) / Self.duration
            let width = max(1.35, radius * 0.027)
            let cyan = Color(hex: 0x74E0EB)
            let violet = Color(hex: 0xAB83FF)

            for index in Self.cues.indices {
                let delta = abs(loop - Self.cues[index])
                let slip = max(0, 1 - min(delta, 1 - delta) / 0.094)
                let tear = glitch ? slip * slip * (3 - 2 * slip) : 0
                let start = Self.seams[index] + 0.035 + tear * 0.078
                let end = Self.seams[index + 1] - 0.033 - tear * 0.039
                let sign: CGFloat = index.isMultiple(of: 2) ? 1 : -1
                let offset = sign * radius * tear * 0.10
                let drift = glitch ? CGFloat(sin(2 * .pi * loop + Double(index))) * radius * 0.018 : 0
                let origin = CGPoint(x: center.x + offset, y: center.y + drift)

                func arc(center: CGPoint, from: Double, to: Double) -> Path {
                    Path { path in
                        path.addArc(center: center, radius: radius, startAngle: .radians(from),
                                    endAngle: .radians(to), clockwise: false)
                    }
                }

                let fringe = radius * (0.017 + 0.033 * tear)
                let cool = CGPoint(x: origin.x - fringe, y: origin.y - fringe * 0.24)
                let hot = CGPoint(x: origin.x + fringe, y: origin.y + fringe * 0.28)
                let main = arc(center: origin, from: start, to: end)
                context.stroke(main, with: .color(ConsolePalette.ink.opacity(0.14)), lineWidth: width * 3.6)
                if glitch {
                    context.stroke(arc(center: cool, from: start + 0.05, to: end),
                                   with: .color(cyan.opacity(0.21 + 0.45 * tear)), lineWidth: width * 1.24)
                    context.stroke(arc(center: hot, from: start, to: end - 0.045),
                                   with: .color(violet.opacity(0.25 + 0.42 * tear)), lineWidth: width * 1.18)
                }
                context.stroke(main, with: .color(ConsolePalette.ink.opacity(0.57 - 0.20 * tear)),
                               style: StrokeStyle(lineWidth: width, lineCap: .round))
                if tear > 0.03 {
                    let shear = CGPoint(x: origin.x - sign * radius * 0.125 * tear, y: origin.y + radius * 0.019)
                    let fragment = arc(center: shear, from: end - 0.16, to: end + 0.015)
                    context.stroke(fragment, with: .color(cyan.opacity(0.46 * tear)), lineWidth: width * 0.68)
                }
            }
        }
        .blur(radius: 1.25)
    }
}
