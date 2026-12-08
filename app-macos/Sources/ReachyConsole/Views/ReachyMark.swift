import SwiftUI

struct ReachyMark: View {
    let phase: DialogueStageState.Phase
    let level: Double
    var shadow = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let amplitude = reduceMotion ? 1 : phase == .thinking ? 0.92 : 1 + level * 0.14
        Canvas { context, size in
            func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { .init(x: x * size.width, y: y * size.height) }
            let fold = Path { path in
                path.move(to: p(0.014, 0.48))
                path.addCurve(to: p(0.29, 0.43), control1: p(0.014, -0.03), control2: p(0.14, -0.06))
                path.addCurve(to: p(0.60, 0.62), control1: p(0.41, 0.82), control2: p(0.49, 0.94))
                path.addCurve(to: p(0.85, 0.07), control1: p(0.71, 0.31), control2: p(0.78, 0.07))
                path.addCurve(to: p(0.986, 0.50), control1: p(0.92, 0.07), control2: p(0.986, 0.24))
            }
            let face = Path { path in
                path.move(to: p(0.986, 0.50))
                path.addCurve(to: p(0.86, 0.91), control1: p(0.986, 0.81), control2: p(0.92, 0.94))
                path.addCurve(to: p(0.45, 0.18), control1: p(0.76, 0.85), control2: p(0.53, 0.10))
                path.addCurve(to: p(0.10, 0.86), control1: p(0.34, 0.29), control2: p(0.21, 0.84))
                path.addCurve(to: p(0.014, 0.48), control1: p(0.046, 0.87), control2: p(0.014, 0.72))
            }
            let weight = size.width * (shadow ? 0.011 : 0.024)
            let style = StrokeStyle(lineWidth: weight, lineCap: .round)
            if shadow {
                context.stroke(face, with: .color(ConsolePalette.ink), style: style)
                context.stroke(fold, with: .color(ConsolePalette.ink), style: style)
                return
            }
            let satin = Gradient(colors: [Color(hex: 0xFFFDF0), Color(hex: 0xD7D6CC), .white])
            let pearl = Gradient(colors: [.white, Color(hex: 0xFFFFF8), Color(hex: 0xFFF1CB)])
            func draw(_ path: Path, _ gradient: Gradient, in layer: GraphicsContext) {
                layer.stroke(path, with: .linearGradient(gradient, startPoint: p(0, 0), endPoint: p(0, 1)),
                             style: style)
            }
            draw(fold, satin, in: context)
            draw(face, pearl, in: context)
            // This crossing passes over the bright face; the left crossing remains under it.
            context.drawLayer { layer in
                layer.clip(to: Path(CGRect(x: size.width * 0.57, y: 0,
                                           width: size.width * 0.13, height: size.height)))
                draw(fold, satin, in: layer)
            }
        }
        .shadow(color: shadow ? .clear : ConsolePalette.ink.opacity(0.14), radius: 2, x: 0, y: 2)
        .blur(radius: shadow ? 12 : 0)
        .opacity(shadow ? 0.24 : 1)
        .scaleEffect(x: 1, y: amplitude)
        .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: amplitude)
        .accessibilityHidden(true)
    }
}
