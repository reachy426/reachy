import SwiftUI

struct DialogueStageView: View {
    @Environment(AppModel.self) private var model
    @State private var transcriptTime = Date.now
    let startupAt: Date?

    private var state: DialogueStageState { model.demo.running ? model.demo.dialogue : model.dialogue }
    private var status: String {
        if model.demo.running { return "本机演示 · \(state.phase.label)" }
        if model.launchWithoutRobot || model.state?.fake == true { return "演示待机" }
        if model.busy { return "正在连接" }
        if !model.connected { return "未连接机器人" }
        if !model.session.active { return "已连接 · 待机" }
        return model.session.mode == "walle" ? "桌面宠物模式" : state.phase.label
    }

    var body: some View {
        GeometryReader { proxy in
            let markSize = CGSize(width: proxy.size.width * 0.70, height: proxy.size.height * 0.38)
            let radius = StartupRibbon.radius(in: markSize)
            let center = CGPoint(x: proxy.size.width / 2, y: proxy.size.height * 0.43)
            ZStack(alignment: .top) {
                VoiceHalo(phase: state.phase, level: state.level, radius: radius)
                    .frame(width: min(proxy.size.width * 0.46, proxy.size.height * 0.63),
                           height: proxy.size.height * 0.20)
                    .position(x: center.x, y: center.y + radius * 0.22)
                ReachyMark(phase: state.phase, level: state.level, startupAt: startupAt)
                    .frame(width: markSize.width, height: markSize.height)
                    .position(center)
                subtitles.padding(.top, proxy.size.height * 0.60)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("对话舞台 · \(status)")
        .task(id: state.heardUntil) {
            transcriptTime = .now
            if let expiry = state.heardUntil {
                do { try await Task.sleep(for: .seconds(max(0, expiry.timeIntervalSinceNow))) }
                catch { return }
                transcriptTime = .now
            }
        }
    }

    private var subtitles: some View {
        VStack(spacing: 8) {
            if model.showMyTranscript, let heard = state.transcript(at: transcriptTime) {
                Text("你：\(heard)").consoleFont(15).foregroundStyle(ConsolePalette.muted).lineLimit(2)
            }
            if let caption = state.caption {
                Text(caption).consoleFont(29, medium: true, relativeTo: .title)
                    .accessibilityLabel("小瑞说：\(caption)")
                    .lineLimit(3).minimumScaleFactor(0.74)
            }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: 680)
        .padding(.horizontal, 28)
        .textSelection(.enabled)
    }
}

private struct VoiceHalo: View {
    let phase: DialogueStageState.Phase
    let level: Double
    let radius: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var startedAt: Date?
    @State private var elapsed: TimeInterval = 0

    private var moving: Bool { !reduceMotion && (phase == .listening || phase == .speaking) }

    var body: some View {
        let intensity = reduceMotion ? 0.75 : 0.58 + level * 0.36
        TimelineView(.animation(minimumInterval: 1.0 / 30, paused: !moving)) { tick in
            let runTime = startedAt.map { max(0, tick.date.timeIntervalSince($0)) } ?? 0
            let pose = VoiceHaloPose(seconds: reduceMotion ? 0 : elapsed + runTime, radius: radius)
            ZStack {
                glow(.listening, tint: Color(hex: 0x91B5CD), opacity: intensity)
                glow(.speaking, tint: ConsolePalette.accent, opacity: intensity)
            }
            .blur(radius: 18)
            .scaleEffect(pose.scale)
            .opacity(pose.opacity)
            .offset(pose.offset)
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

    private func glow(_ activePhase: DialogueStageState.Phase, tint: Color, opacity: Double) -> some View {
        Ellipse().fill(EllipticalGradient(colors: [tint.opacity(0.48), tint.opacity(0.15), .clear],
                                          endRadiusFraction: 0.5))
            .opacity(phase == activePhase ? opacity : 0)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.24), value: phase)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: opacity)
    }
}

nonisolated struct VoiceHaloPose {
    let offset: CGSize
    let scale: CGFloat
    let opacity: Double

    init(seconds: TimeInterval, radius: CGFloat) {
        let orbit = 2 * .pi * seconds / 8
        let breath = (1 + cos(2 * .pi * seconds / 4.6)) / 2
        offset = CGSize(width: radius * 0.92 * sin(orbit), height: radius * 0.78 * cos(orbit))
        scale = 0.92 + 0.12 * breath
        opacity = 0.28 + 0.72 * breath
    }
}
