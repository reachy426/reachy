import SwiftUI

struct StageGlyph: View {
    let preset: ConsolePreferences.Mark
    let radius: CGFloat
    var level: Double = 0
    var time: TimeInterval = 0
    var glitch = false

    var body: some View {
        if preset == .fractured {
            FracturedRing(radius: radius, time: time, glitch: glitch)
        } else {
            Canvas { context, size in
                let c = CGPoint(x: size.width / 2, y: size.height / 2)
                let stroke = StrokeStyle(lineWidth: max(1.3, radius * 0.03), lineCap: .round)
                func circle(center: CGPoint = c, radius: CGFloat) -> Path {
                    Path(ellipseIn: CGRect(x: center.x - radius, y: center.y - radius,
                                          width: 2 * radius, height: 2 * radius))
                }
                switch preset {
                case .circle:
                    context.stroke(circle(radius: radius), with: .color(ConsolePalette.ink), style: stroke)
                case .echo:
                    context.stroke(circle(radius: radius), with: .color(ConsolePalette.ink.opacity(0.38)), style: stroke)
                    context.stroke(circle(radius: radius * (0.67 + level * 0.11)),
                                   with: .color(ConsolePalette.ink), style: stroke)
                case .wave:
                    let wave = Path { path in
                        for i in 0...48 {
                            let x = Double(i) / 24 - 1
                            let y = sin(x * 2.5 * .pi) * max(0, 1 - x * x) * (0.19 + level * 0.34)
                            let point = CGPoint(x: c.x + radius * x, y: c.y + radius * y)
                            if i == 0 { path.move(to: point) } else { path.addLine(to: point) }
                        }
                    }
                    context.stroke(wave, with: .color(ConsolePalette.ink), style: stroke)
                case .dots:
                    for side in [-1.0, 1.0] {
                        let point = CGPoint(x: c.x + side * radius * (0.32 + level * 0.13), y: c.y)
                        context.fill(circle(center: point, radius: radius * (0.10 + level * 0.06)),
                                     with: .color(ConsolePalette.ink))
                    }
                case .fractured: break
                }
            }
        }
    }
}
