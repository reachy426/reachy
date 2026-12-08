import SwiftUI

struct VoiceHalo: View {
    let phase: DialogueStageState.Phase
    let level: Double
    let radius: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var startedAt: Date?
    @State private var elapsed: TimeInterval = 0
    @State private var seed = Double.random(in: 0..<(2 * .pi))

    private var moving: Bool { !reduceMotion && (phase == .listening || phase == .speaking) }

    var body: some View {
        let intensity = reduceMotion ? 0.75 : 0.56 + level * 0.38
        TimelineView(.animation(minimumInterval: 1.0 / 30, paused: !moving)) { tick in
            let runTime = startedAt.map { max(0, tick.date.timeIntervalSince($0)) } ?? 0
            let frame = HaloFlowFrame(seconds: reduceMotion ? 0 : elapsed + runTime, seed: seed)
            ZStack {
                glow(.listening, tint: Color(hex: 0x91B5CD), intensity: intensity, frame: frame)
                glow(.speaking, tint: ConsolePalette.accent, intensity: intensity, frame: frame)
            }
            .opacity(reduceMotion ? 1 : frame.brightness)
        }
        .onChange(of: moving, initial: true) { _, moving in
            if moving {
                startedAt = .now
            } else if let startedAt {
                elapsed += max(0, Date.now.timeIntervalSince(startedAt))
                self.startedAt = nil
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    private func glow(_ activePhase: DialogueStageState.Phase, tint: Color,
                      intensity: Double, frame: HaloFlowFrame) -> some View {
        HaloLight(frame: frame, radius: radius, tint: tint)
            .opacity(phase == activePhase ? intensity : 0)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.24), value: phase)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: intensity)
    }
}

struct HaloLight: View {
    let frame: HaloFlowFrame
    let radius: CGFloat
    let tint: Color

    var body: some View {
        Canvas { context, size in
            let center = CGPoint(x: size.width / 2, y: size.height / 2)
            let sections = (0...40).map { frame.section(Double($0) / 40, radius: radius) }
            let light = sections[26].point(center: center)

            func band(thickness: Double) -> Path {
                let outside = sections.map { $0.point(center: center, edge: thickness) }
                let inside = sections.reversed().map { $0.point(center: center, edge: -thickness) }
                return Path { path in
                    path.addLines(outside + inside)
                    path.closeSubpath()
                }
            }

            context.fill(band(thickness: 1.38), with: .radialGradient(
                Gradient(colors: [tint.opacity(0.56), tint.opacity(0.29), .clear]),
                center: light, startRadius: 0, endRadius: radius * 1.55
            ))
            context.fill(band(thickness: 0.57), with: .radialGradient(
                Gradient(colors: [tint.opacity(0.25), .clear]),
                center: light, startRadius: 0, endRadius: radius * 0.86
            ))
        }
        .blur(radius: max(12, radius * 0.23))
    }
}

nonisolated struct HaloFlowFrame {
    let seconds: TimeInterval
    let orbit: Double
    let span: Double
    let brightness: Double

    init(seconds: TimeInterval, seed: Double) {
        self.seconds = seconds
        orbit = .pi / 2 + 2 * .pi * seconds / 8
        span = 1.70 + 0.46 * sin(1.43 * seconds + 0.65) + 0.31 * sin(0.79 * seconds + 0.82)
        // Slow phase and amplitude modulation vary each breath without jumps between frames.
        let phase = 1.56 * seconds
            + 0.50 * (sin(0.62 * seconds + seed) - sin(seed))
            + 0.44 * (sin(1.17 * seconds - 0.73 * seed) - sin(-0.73 * seed))
        let breath = pow((1 + cos(phase)) / 2, 1.35)
        let peak = 0.78 + 0.10 * sin(0.77 * seconds + seed) + 0.12 * cos(0.34 * seconds + seed)
        brightness = 0.18 + 0.82 * peak * (0.04 + 0.96 * breath)
    }

    struct Section {
        let angle: Double
        let distance: Double
        let halfWidth: Double

        func point(center: CGPoint, edge: Double = 0) -> CGPoint {
            let radius = distance + edge * halfWidth
            return CGPoint(x: center.x + radius * cos(angle), y: center.y + radius * sin(angle))
        }
    }

    // Fractions run from the fine tail to the wider leading shoulder and then to the nose.
    func section(_ fraction: Double, radius: Double) -> Section {
        let angle = orbit + span * (fraction - 0.62)
        let ripple = 0.14 * sin(6.8 * fraction - 2.35 * seconds) + 0.055 * sin(14 * fraction + 2.9 * seconds)
        let swell = 0.38 + 0.085 * sin(1.86 * seconds + 1.4) + 0.06 * sin(3.4 * seconds + 5 * fraction)
        let taper = sin(.pi * fraction) * (0.28 + 0.98 * fraction)
        return Section(angle: angle, distance: radius * (1.08 + ripple), halfWidth: radius * taper * swell)
    }
}
