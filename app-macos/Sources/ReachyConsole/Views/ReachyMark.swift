import SwiftUI

struct ReachyMark: View {
    let phase: DialogueStageState.Phase
    let level: Double
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let signal = reduceMotion ? 0 : level
        let contraction = phase == .thinking && !reduceMotion ? 0.94 : 1.0
        ZStack {
            Circle().strokeBorder(.white.opacity(0.07), lineWidth: 1)
                .padding(2)
            Circle().strokeBorder(ink.opacity(0.28), lineWidth: 1)
                .padding(15)
                .scaleEffect(contraction + signal * 0.035)
            Circle().trim(from: 0.08, to: 0.17)
                .stroke(accent.opacity(phase == .ready ? 0.60 : 1), style: .init(lineWidth: 1, lineCap: .round))
                .rotationEffect(.degrees(-90))
                .padding(16)
                .scaleEffect(contraction + signal * 0.035)
            GeometryReader { proxy in
                let size = proxy.size.width
                robot.frame(width: size * 0.58, height: size * 0.58)
                    .position(x: size / 2, y: size / 2)
                    .scaleEffect(contraction + signal * 0.04)
            }
        }
        .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: phase)
        .animation(reduceMotion ? nil : .easeOut(duration: 0.13), value: signal)
        .accessibilityHidden(true)
    }

    private let ink = Color(red: 0.97, green: 0.90, blue: 0.85)
    private let accent = Color(red: 0.98, green: 0.60, blue: 0.45)

    private var robot: some View {
        ZStack {
            ReachyOutline().fill(.black.opacity(0.12))
            ReachyOutline().stroke(ink, style: StrokeStyle(lineWidth: 1.65, lineCap: .round, lineJoin: .round))
            HStack(spacing: 20) {
                Circle().fill(ink).frame(width: 5, height: 5)
                Circle().fill(ink).frame(width: 5, height: 5)
            }.offset(y: -4)
        }
    }
}

private nonisolated struct ReachyOutline: Shape {
    func path(in rect: CGRect) -> Path {
        func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            .init(x: rect.minX + x * rect.width, y: rect.minY + y * rect.height)
        }
        var path = Path()
        // Crown, shell, cheek seam and short pedestal follow the physical silhouette.
        path.move(to: p(0.26, 0.37)); path.addLine(to: p(0.17, 0.13)); path.addLine(to: p(0.14, 0.12))
        path.move(to: p(0.74, 0.37)); path.addLine(to: p(0.83, 0.13)); path.addLine(to: p(0.86, 0.12))
        path.move(to: p(0.50, 0.32))
        path.addQuadCurve(to: p(0.84, 0.51), control: p(0.84, 0.32))
        path.addQuadCurve(to: p(0.50, 0.68), control: p(0.84, 0.68))
        path.addQuadCurve(to: p(0.16, 0.51), control: p(0.16, 0.68))
        path.addQuadCurve(to: p(0.50, 0.32), control: p(0.16, 0.32))
        path.closeSubpath()
        path.move(to: p(0.40, 0.68)); path.addLine(to: p(0.40, 0.76))
        path.move(to: p(0.60, 0.68)); path.addLine(to: p(0.60, 0.76))
        path.move(to: p(0.32, 0.85))
        path.addQuadCurve(to: p(0.50, 0.76), control: p(0.34, 0.76))
        path.addQuadCurve(to: p(0.68, 0.85), control: p(0.66, 0.76))
        path.addLine(to: p(0.32, 0.85)); path.closeSubpath()
        return path
    }
}
