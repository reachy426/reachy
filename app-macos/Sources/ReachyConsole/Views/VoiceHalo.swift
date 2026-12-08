import SwiftUI

struct VoiceHalo: View {
    let phase: DialogueStageState.Phase
    let level: Double
    let radius: CGFloat
    var musicAccent: MusicStageBeat.Pulse? = nil
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.stageAppearance) private var appearance
    @State private var startedAt: Date?
    @State private var elapsed: TimeInterval = 0
    @State private var motion: HaloMotion?

    private var moving: Bool { !reduceMotion && (phase == .listening || phase == .speaking || musicAccent != nil) }

    var body: some View {
        let intensity = reduceMotion ? 0.75 : 0.65 + level * 0.30
        StageFrames(interval: 1.0 / 60, paused: !moving) { date in
            let runTime = startedAt.map { max(0, date.timeIntervalSince($0)) } ?? 0
            let frame = (motion ?? .preview).frame(at: reduceMotion ? 0 : elapsed + runTime)
            ZStack {
                glow(.listening, intensity: intensity, frame: frame)
                let pulse = reduceMotion ? 0 : musicAccent?.energy(at: date) ?? 0
                glow(.speaking, intensity: intensity, frame: frame, musicPulse: pulse)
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

    private func glow(_ activePhase: DialogueStageState.Phase, intensity: Double, frame: HaloFlowFrame,
                      musicPulse: Double = 0) -> some View {
        HaloLight(frame: frame, radius: radius, warm: activePhase == .speaking,
                  tintRGB: activePhase == .speaking ? appearance.speakTint : appearance.listenTint)
            .scaleEffect(1 + 0.18 * musicPulse)
            .opacity(max(phase == activePhase ? intensity : 0, musicPulse))
            .animation(reduceMotion ? nil : .easeOut(duration: 0.24), value: phase)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: intensity)
    }
}

struct HaloLight: View {
    let frame: HaloFlowFrame
    let radius: CGFloat
    let warm: Bool
    var tintRGB: UInt32? = nil

    var body: some View {
        Canvas { context, size in
            let center = CGPoint(x: size.width / 2, y: size.height / 2)
            let tint: Color
            if let tintRGB {
                let chosen = Color(hex: tintRGB)
                tint = chosen.mix(with: frame.tint >= 0 ? .white : .black, by: abs(frame.tint) * 0.14)
            } else {
                let hue = warm ? 0.091 + frame.tint * 0.04 : 0.55 + frame.tint * 0.044
                tint = Color(hue: hue, saturation: 0.63, brightness: 1)
            }

            func fog(at point: CGPoint, extent: CGFloat, opacity: Double) {
                let bounds = CGRect(x: point.x - extent, y: point.y - extent,
                                    width: 2 * extent, height: 2 * extent)
                let gradient = Gradient(stops: [.init(color: tint.opacity(opacity), location: 0),
                                                .init(color: tint.opacity(opacity * 0.56), location: 0.69),
                                                .init(color: .clear, location: 1)])
                context.fill(Path(ellipseIn: bounds), with: .radialGradient(
                    gradient, center: point, startRadius: 0, endRadius: extent))
            }

            fog(at: center, extent: radius * frame.spread, opacity: 0.43 * frame.brightness)
            for cloud in frame.clouds {
                fog(at: cloud.center(around: center, radius: radius), extent: radius * cloud.spread,
                    opacity: cloud.opacity * frame.brightness)
            }
        }
        // 之前这里是 .blur(radius: 0.26 * radius)：全屏下等于对整层做 100+px 高斯，
        // 每帧一次离屏重绘。渐变本身已经够软，模糊是纯开销。
        .drawingGroup(opaque: false, colorMode: .linear)
    }
}
