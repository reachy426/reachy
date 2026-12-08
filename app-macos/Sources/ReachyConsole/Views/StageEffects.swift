import SwiftUI

struct StageEffects: ViewModifier {
    let radius: CGFloat
    let time: Double
    let signal: Double
    let glitch: Bool
    let stripe: Bool
    let reduced: Bool

    func body(content: Content) -> some View {
        content
            .background {
                if stripe, !reduced {
                    content.colorMultiply(Color(hex: 0x88F0CF))
                        .blur(radius: min(3, radius * 0.039))
                        .offset(x: 1.5).opacity(0.44)
                }
            }
            .overlay {
                let tear = glitch ? Self.strength(at: time, signal: signal, reduced: reduced) : 0
                if tear > 0.02 {
                    ForEach(0..<3) { i in
                        let offset = (i.isMultiple(of: 2) ? 1.0 : -1.0) * radius * (0.06 + 0.23 * tear)
                        let y = Double(i - 1) * radius * 0.37 + radius * 0.18 * sin(floor(time * 8))
                        content
                            .colorMultiply(Color(hex: i == 1 ? 0xFF518E : 0x4BF0EA))
                            .offset(x: offset)
                            .mask { Rectangle().frame(height: radius * (i == 1 ? 0.088 : 0.042)).offset(y: y) }
                            .opacity(0.72 + tear * 0.21)
                    }
                }
            }
            .overlay {
                if stripe {
                    Canvas { context, size in
                        var lines = Path()
                        for i in stride(from: 0, to: Int(size.height), by: 4) {
                            lines.move(to: CGPoint(x: 0, y: i))
                            lines.addLine(to: CGPoint(x: size.width, y: CGFloat(i)))
                        }
                        context.stroke(lines, with: .color(.black.opacity(0.46)), lineWidth: 1)
                    }
                    .mask { content }
                    .allowsHitTesting(false)
                }
            }
    }

    nonisolated static func strength(at time: Double, signal: Double, reduced: Bool = false) -> Double {
        guard !reduced else { return 0 }
        // Short, local signal breaks. Never flash the whole stage.
        let clock = max(0, time).truncatingRemainder(dividingBy: 5.7)
        let flick = max(0, 1 - abs(clock - 1.27) / 0.075)
                 + max(0, 1 - abs(clock - 4.12) / 0.09)
        return min(1, flick * 0.61 + max(0, signal - 0.24) * 1.2)
    }
}
