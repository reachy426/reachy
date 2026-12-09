import SwiftUI

struct DialogueStageView: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.stageFullScreen) private var fullScreen
    @Environment(\.stageAppearance) private var appearance
    @State private var transcriptTime = Date.now
    @State private var clock = StageFrameClock()
    @State private var introActive = true
    @State private var expiredBeat: Date?
    let startupAt: Date?
    private var state: DialogueStageState { model.demo.running ? model.demo.dialogue : model.dialogue }
    private var heard: String? { model.showMyTranscript ? state.transcript(at: transcriptTime) : nil }
    private var showGlow: Bool { model.showTranscriptGlow && heard != nil }
    private var musicTextVisible: Bool { !model.demo.running && state.phase == .ready && heard == nil }
    private var playingIntro: Bool {
        guard introActive, !reduceMotion, let startupAt else { return false }
        return Date.now.timeIntervalSince(startupAt) < GlyphOverture.duration
    }
    private var stageOff: Bool { model.reachyOff && !playingIntro }
    private var offLabel: String? {
        stageOff ? appearance.offLabel.text(custom: appearance.offLabelText) : nil
    }
    private var status: String {
        if model.demo.running { return locale.message("本机演示 · \(locale.ui(state.phase.label))") }
        if model.launchWithoutRobot || model.state?.fake == true { return locale.ui("演示待机") }
        if model.session.active {
            switch model.session.mode {
            case "walle": return locale.ui("桌面宠物模式")
            case "music": return locale.ui("听歌模式")
            default: return locale.ui(state.phase.label)
            }
        }
        if model.sessionStarting { return locale.ui("正在加载语音模型") }
        if let issue = model.audioIssue { return locale.ui(issue) }
        if model.busy { return locale.ui("正在启动后端") }
        if !model.errorText.isEmpty { return locale.ui("互动未就绪") }
        return model.connected ? locale.ui("已连接 · 待机") : locale.ui("本机待机")
    }
    var body: some View {
        let profile = appearance.glyph(reachyOff: stageOff)
        let beat = reduceMotion || model.demo.running ? MusicStageBeat() : model.musicBeat
        let musicPlaying = !model.demo.running && (model.musicText.title != nil || beat.kickIndex != nil)
        let beatEnd = beat.end
        let pulsing = beatEnd.map { $0 != expiredBeat && $0 > .now } ?? false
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
                if let offLabel {
                    Text(verbatim: offLabel)
                        .font(.caption.weight(.medium)).foregroundStyle(ConsolePalette.reachyOffLabel)
                        .lineLimit(1).frame(maxWidth: proxy.size.width * 0.7)
                        .position(x: center.x, y: proxy.size.height * 0.12)
                        .accessibilityHidden(true)
                }
                ZStack {
                    VoiceHalo(phase: state.phase, level: state.level, radius: radius, accent: state.accent,
                              musicAccent: pulsing ? beat.accent : nil, reachyOff: stageOff, musicPlaying: musicPlaying,
                              kickIndex: beat.kickIndex, cover: model.musicText.artwork?.available(offline: model.offline))
                        .frame(width: radius * 5.8, height: radius * 5.8)
                    ReachyMark(phase: state.phase, level: state.level, startupAt: startupAt,
                               pitch: state.pitch, accent: state.accent, cadence: state.cadence,
                               kick: pulsing ? beat.kick : nil, kickIndex: beat.kickIndex, reachyOff: stageOff)
                        .frame(width: markSize.width, height: markSize.height)
                }
                .modifier(StageDisplayOptics(mode: appearance.displayMode, kick: beat.kick))
                .position(center)
                if musicTextVisible, appearance.musicTitle.visible, let title = model.musicText.title {
                    DialogueTypeface(text: title, speaker: .musicTitle)
                        .lineLimit(1).minimumScaleFactor(0.75)
                        .frame(maxWidth: min(680, proxy.size.width * 0.8))
                        .position(x: center.x, y: proxy.size.height * 0.23)
                }
                DialogueStageCaptions(state: state, heard: heard,
                                      lyric: musicTextVisible && appearance.musicLyric.visible ? model.musicText.line : nil)
                    .padding(.top, proxy.size.height * 0.60)
                    .id(state.presentationID)
            }
        }
        .environment(\.stageClock, clock)
        .background(StageFrameDriver(
            clock: clock,
            active: !reduceMotion && (pulsing || (musicPlaying && profile.haloEffect == .flow) || showGlow || state.phase == .listening
                || state.phase == .speaking || appearance.displayMode.animates || profile.glitch || profile.mark.hasIdleMotion
                || (profile.mark.usesSharedPose && profile.motion != .voice) || playingIntro),
            fullScreen: fullScreen).frame(width: 0, height: 0))
        .task(id: beatEnd) {
            guard let beatEnd else { return }
            do { try await Task.sleep(for: .seconds(max(0, beatEnd.timeIntervalSinceNow))) }
            catch { return }
            expiredBeat = beatEnd
        }
        .task(id: startupAt) {
            guard let startupAt else { introActive = false; return }
            do { try await Task.sleep(for: .seconds(max(0, GlyphOverture.duration + startupAt.timeIntervalSinceNow))) }
            catch { return }
            introActive = false
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(locale.message("对话舞台 · \(status)")
                            + (offLabel.map { " · " + $0 } ?? ""))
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

}

struct TranscriptLamp: View {
    @Environment(\.stageAppearance) private var appearance
    let reduceMotion: Bool
    let start: Date?

    var body: some View {
        StageFrames(interval: 1.0 / 60, paused: reduceMotion) { date in
            let seconds = start.map { max(0, date.timeIntervalSince($0)) } ?? 0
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
