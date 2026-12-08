import SwiftUI

struct VoiceHalo: View {
    let phase: DialogueStageState.Phase
    let level: Double
    let radius: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var startedAt: Date?
    @State private var elapsed: TimeInterval = 0
    @State private var motion: HaloMotion?

    private var moving: Bool { !reduceMotion && (phase == .listening || phase == .speaking) }

    var body: some View {
        let intensity = reduceMotion ? 0.75 : 0.65 + level * 0.30
        TimelineView(.animation(minimumInterval: 1.0 / 30, paused: !moving)) { tick in
            let runTime = startedAt.map { max(0, tick.date.timeIntervalSince($0)) } ?? 0
            let frame = (motion ?? .preview).frame(at: reduceMotion ? 0 : elapsed + runTime)
            ZStack {
                glow(.listening, intensity: intensity, frame: frame)
                glow(.speaking, intensity: intensity, frame: frame)
            }
        }
        .onChange(of: moving, initial: true) { _, moving in
            if moving {
                if motion == nil { motion = HaloMotion(seed: UInt64.random(in: .min ... .max)) }
                startedAt = .now
            } else if let startedAt {
                elapsed += max(0, Date.now.timeIntervalSince(startedAt))
                self.startedAt = nil
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    private func glow(_ activePhase: DialogueStageState.Phase, intensity: Double, frame: HaloFlowFrame) -> some View {
        HaloLight(frame: frame, radius: radius, warm: activePhase == .speaking)
            .opacity(phase == activePhase ? intensity : 0)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.24), value: phase)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: intensity)
    }
}

struct HaloLight: View {
    let frame: HaloFlowFrame
    let radius: CGFloat
    let warm: Bool

    var body: some View {
        Canvas { context, size in
            let center = CGPoint(x: size.width / 2, y: size.height / 2)
            let hue = warm ? 0.092 + frame.tint * 0.052 : 0.55 + frame.tint * 0.074
            let tint = Color(hue: hue, saturation: frame.saturation, brightness: 1)
            let field = frame.diffusion(center: center, radius: radius)
            let fog = 0.59 + 0.32 * frame.brightness
            context.fill(Path(ellipseIn: field), with: .radialGradient(
                Gradient(stops: [.init(color: tint.opacity(0.38 * fog), location: 0),
                                 .init(color: tint.opacity(0.31 * fog), location: 0.44),
                                 .init(color: tint.opacity(0.14 * fog), location: 0.80),
                                 .init(color: .clear, location: 1)]),
                center: CGPoint(x: field.midX, y: field.midY), startRadius: 0,
                endRadius: min(field.width, field.height) / 2
            ))

            let sections = (0...36).map { frame.section(Double($0) / 36, radius: radius) }
            let light = frame.section(0.5 + 0.19 * tanh(frame.velocity), radius: radius).point(center: center)
            let outside = sections.map { $0.point(center: center, edge: 1.29) }
            let inside = sections.reversed().map { $0.point(center: center, edge: -1.29) }
            let ribbon = Path { path in
                path.addLines(outside + inside)
                path.closeSubpath()
            }
            context.fill(ribbon, with: .radialGradient(
                Gradient(colors: [tint.opacity(0.73 * frame.brightness), tint.opacity(0.35 * frame.brightness), .clear]),
                center: light, startRadius: 0, endRadius: radius * 1.94
            ))
        }
        .blur(radius: max(14, radius * 0.26))
    }
}
