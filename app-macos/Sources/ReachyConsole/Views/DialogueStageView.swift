import SwiftUI

struct DialogueStageView: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var transcriptTime = Date.now
    let startupAt: Date?

    private var state: DialogueStageState { model.demo.running ? model.demo.dialogue : model.dialogue }
    private var heard: String? { model.showMyTranscript ? state.transcript(at: transcriptTime) : nil }
    private var showGlow: Bool { model.showTranscriptGlow && heard != nil }
    private var status: String {
        if model.demo.running { return locale.message("本机演示 · \(locale.ui(state.phase.label))") }
        if model.launchWithoutRobot || model.state?.fake == true { return locale.ui("演示待机") }
        if model.busy { return locale.ui("正在连接") }
        if !model.connected { return locale.ui("未连接机器人") }
        if !model.session.active { return locale.ui("已连接 · 待机") }
        return model.session.mode == "walle" ? locale.ui("桌面宠物模式") : locale.ui(state.phase.label)
    }

    var body: some View {
        GeometryReader { proxy in
            let markSize = CGSize(width: proxy.size.width * 0.70, height: proxy.size.height * 0.38)
            let radius = StartupRibbon.radius(in: markSize)
            let center = CGPoint(x: proxy.size.width / 2, y: proxy.size.height * 0.43)
            ZStack(alignment: .top) {
                ZStack {
                    if showGlow {
                        TranscriptLamp(reduceMotion: reduceMotion, start: state.heardAt)
                            .transition(.opacity)
                    }
                }
                .frame(width: proxy.size.width, height: proxy.size.height * 0.34)
                .position(x: center.x, y: proxy.size.height * 0.83)
                .animation(transitionTiming, value: showGlow)
                .id(state.presentationID)
                VoiceHalo(phase: state.phase, level: state.level, radius: radius)
                    .frame(width: radius * 5.8, height: radius * 5.8)
                    .position(center)
                ReachyMark(phase: state.phase, level: state.level, startupAt: startupAt,
                           pitch: state.pitch, accent: state.accent)
                    .frame(width: markSize.width, height: markSize.height)
                    .position(center)
                subtitles.padding(.top, proxy.size.height * 0.60)
                    .id(state.presentationID)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(locale.message("对话舞台 · \(status)"))
        .task(id: state.heardUntil) {
            transcriptTime = .now
            if let expiry = state.heardUntil {
                do { try await Task.sleep(for: .seconds(max(0, expiry.timeIntervalSinceNow))) }
                catch { return }
                transcriptTime = .now
            }
        }
    }

    private var transitionTiming: Animation { .easeOut(duration: reduceMotion ? 0.16 : 0.22) }

    private var subtitleTransition: AnyTransition {
        .asymmetric(insertion: reduceMotion ? .opacity : .opacity.combined(with: .offset(y: 2)),
                    removal: .opacity)
    }

    private var subtitles: some View {
        VStack(spacing: 8) {
            ZStack {
                if let heard {
                    Text(locale.message("你：\(heard)")).consoleFont(10.5).foregroundStyle(ConsolePalette.muted).lineLimit(2)
                        .id(heard)
                        .transition(subtitleTransition)
                }
            }
            .animation(transitionTiming, value: heard)
            ZStack {
                if let caption = state.caption {
                    Text(caption).consoleFont(20.3, medium: true, relativeTo: .title)
                        .accessibilityLabel(locale.message("小瑞说：\(caption)"))
                        .lineLimit(3).minimumScaleFactor(0.74)
                        .id(caption)
                        .transition(subtitleTransition)
                }
            }
            .animation(transitionTiming, value: state.caption)
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: 680)
        .padding(.horizontal, 28)
        .textSelection(.enabled)
    }
}

struct TranscriptLamp: View {
    @Environment(\.stageAppearance) private var appearance
    let reduceMotion: Bool
    let start: Date?

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 24, paused: reduceMotion)) { tick in
            let seconds = start.map { max(0, tick.date.timeIntervalSince($0)) } ?? 0
            let strength = reduceMotion ? 0.67 : Self.intensity(at: seconds)
            let tint = Color(hex: appearance.transcriptTint)
            LinearGradient(stops: [
                .init(color: .clear, location: 0),
                .init(color: tint.opacity(0.08), location: 0.42),
                .init(color: tint.opacity(0.23), location: 1),
            ], startPoint: .top, endPoint: .bottom)
            .overlay {
                EllipticalGradient(colors: [tint.opacity(0.20), .clear],
                                   center: .bottom, endRadiusFraction: 0.64)
            }
            .opacity(strength)
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    nonisolated static func intensity(at seconds: TimeInterval) -> Double {
        0.28 + 0.64 * (1 - cos(2 * .pi * seconds / 3.2)) / 2
    }
}
