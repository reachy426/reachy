import SwiftUI

struct DialogueStageView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var transcriptTime = Date.now
    let startupAt: Date?

    private var state: DialogueStageState { model.demo.running ? model.demo.dialogue : model.dialogue }
    private var heard: String? { model.showMyTranscript ? state.transcript(at: transcriptTime) : nil }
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
                    .frame(width: radius * 5.8, height: radius * 5.8)
                    .position(center)
                ReachyMark(phase: state.phase, level: state.level, startupAt: startupAt)
                    .frame(width: markSize.width, height: markSize.height)
                    .position(center)
                subtitles.padding(.top, proxy.size.height * 0.60)
                ZStack {
                    if heard != nil {
                        TranscriptLamp(reduceMotion: reduceMotion, start: state.heardUntil?.addingTimeInterval(-4))
                            .transition(.opacity)
                    }
                }
                .position(x: center.x, y: proxy.size.height * 0.89)
                .animation(reduceMotion ? nil : .easeOut(duration: 0.22), value: heard != nil)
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
            if let heard {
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

struct TranscriptLamp: View {
    let reduceMotion: Bool
    let start: Date?

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 24, paused: reduceMotion)) { tick in
            let seconds = start.map { max(0, tick.date.timeIntervalSince($0)) } ?? 0
            let strength = reduceMotion ? 0.67 : Self.intensity(at: seconds)
            Capsule().fill(Color(hex: 0xA4DFE6))
                .frame(width: 34, height: 2.5)
                .shadow(color: Color(hex: 0x7BCCDB).opacity(0.72), radius: 8)
                .opacity(strength)
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    nonisolated static func intensity(at seconds: TimeInterval) -> Double {
        0.28 + 0.64 * (1 - cos(2 * .pi * seconds / 3.2)) / 2
    }
}
