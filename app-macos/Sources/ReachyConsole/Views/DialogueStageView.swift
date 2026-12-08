import SwiftUI

struct DialogueStageView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @State private var transcriptTime = Date.now

    private let bone = Color(red: 0.97, green: 0.91, blue: 0.87)
    private let quiet = Color(red: 0.82, green: 0.71, blue: 0.69)
    private let copper = Color(red: 1, green: 0.72, blue: 0.59)

    private var state: DialogueStageState { model.demo.running ? model.demo.dialogue : model.dialogue }
    private var demo: Bool { model.launchWithoutRobot || model.demo.running || model.state?.fake == true }
    private var microphoneActive: Bool { !demo && model.connected && model.session.active }
    private var capturing: Bool { microphoneActive && model.session.mode == "voice" }
    private var status: String {
        if model.demo.running { return state.phase.label }
        if demo { return "演示待机" }
        if model.busy || ["init", "launching", "daemon_probe", "daemon_start", "daemon_ready",
                          "sdk_connect", "motors_enabled", "neutral_pose", "reconnecting"].contains(model.stage) {
            return "正在连接"
        }
        if !model.connected { return "未连接机器人" }
        if model.session.mode == "walle", microphoneActive { return "桌面宠物模式" }
        return capturing ? state.phase.label : "已连接 · 待机"
    }

    var body: some View {
        GeometryReader { proxy in
            let size = min(260, max(156, proxy.size.height * 0.36))
            VStack(spacing: 0) {
                header
                Spacer(minLength: 12)
                ReachyMark(phase: state.phase, level: state.level)
                    .frame(width: size, height: size)
                VStack(spacing: 7) {
                    Text("小瑞").consoleFont(34, medium: true, relativeTo: .largeTitle)
                        .accessibilityAddTraits(.isHeader)
                    Text(status).consoleFont(13, medium: true).foregroundStyle(copper)
                }
                .padding(.top, 10)
                subtitleAnchor
                Spacer(minLength: 10)
                footer
            }
            .padding(.horizontal, 28)
            .padding(.vertical, 21)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .foregroundStyle(bone)
        .tint(copper)
        .background(stageBackground)
        .task(id: state.heardUntil) {
            transcriptTime = .now
            if let expiry = state.heardUntil {
                do { try await Task.sleep(for: .seconds(max(0, expiry.timeIntervalSinceNow))) }
                catch { return }
                transcriptTime = .now
            }
        }
    }

    private var stageBackground: some View {
        ZStack {
            Color(red: 0.09, green: 0.068, blue: 0.075)
            if !reduceTransparency {
                RadialGradient(colors: [Color(red: 0.34, green: 0.13, blue: 0.15), .clear],
                               center: UnitPoint(x: 0.50, y: 0.36), startRadius: 20, endRadius: 470)
                LinearGradient(colors: [.clear, .black.opacity(0.25)], startPoint: .center, endPoint: .bottom)
            }
        }
    }

    private var header: some View {
        HStack(spacing: 10) {
            Image(systemName: demo ? "play.rectangle" : "cable.connector")
                .font(.system(size: 13, weight: .medium))
                .accessibilityHidden(true)
            Text(demo ? "本机演示" : "Reachy Mini Lite").consoleFont(13, medium: true)
            if demo { Text("不使用麦克风").consoleFont(12).foregroundStyle(quiet) }
            Spacer()
            Button { Task { await model.panic() } } label: {
                Label("急停", systemImage: "hand.raised")
                    .consoleFont(12, medium: true)
            }
            .buttonStyle(.bordered)
            .tint(Color(red: 1, green: 0.48, blue: 0.43))
            .help("停止运动与播报并归位（⌘.）")
            .disabled(!model.connected && !model.demo.running)
        }
        .padding(.bottom, 12)
        .overlay(alignment: .bottom) { Rectangle().fill(bone.opacity(0.14)).frame(height: 1) }
    }

    private var subtitleAnchor: some View {
        Color.clear.frame(height: 148)
            .accessibilityHidden(true)
            .overlay(alignment: .top) {
                VStack(spacing: 8) {
                    if model.showMyTranscript, let heard = state.transcript(at: transcriptTime) {
                        Text("你：\(heard)").consoleFont(14)
                            .foregroundStyle(quiet).lineLimit(2)
                    }
                    if let caption = state.caption {
                        Text(caption).consoleFont(29, medium: true, relativeTo: .title)
                            .accessibilityLabel("小瑞说：\(caption)")
                            .lineLimit(3).minimumScaleFactor(0.74)
                    }
                }
                .multilineTextAlignment(.center)
                .frame(maxWidth: 680)
                .padding(.top, 18)
                .textSelection(.enabled)
            }
    }

    private var footer: some View {
        VStack(spacing: 9) {
            if let message = model.demo.failure ?? (!demo && !model.connected ? model.errorText.nonEmpty : nil) {
                Label(message, systemImage: "exclamationmark.circle")
                    .consoleFont(12).lineLimit(2).foregroundStyle(copper).help(message)
            }
            HStack(spacing: 12) {
                Image(systemName: microphoneActive ? "mic.fill" : "mic.slash")
                    .accessibilityLabel(microphoneActive ? "麦克风已开启" : "麦克风未开启")
                    .foregroundStyle(quiet)
                Toggle("显示我的转录", isOn: Binding(get: { model.showMyTranscript },
                                                          set: { model.showMyTranscript = $0 }))
                    .toggleStyle(.switch).controlSize(.small).consoleFont(12)
                Spacer()
                if model.demo.running {
                    Button("停止演示") { model.demo.stop() }.buttonStyle(.borderedProminent)
                } else {
                    if !microphoneActive {
                        Button(demo ? "播放示例" : "演示对话") {
                            model.demo.start()
                        }
                        .buttonStyle(.bordered)
                    }
                    if !demo {
                        Button(microphoneActive ? "停止并归位" : model.connected ? "开始对话" : "重试连接") {
                            Task {
                                if microphoneActive { await model.stopSession() }
                                else if model.connected { await model.startSession(mode: "voice") }
                                else { await model.connect() }
                            }
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(model.busy)
                    }
                }
            }
            .consoleFont(13, medium: true)
        }
        .padding(.top, 12)
        .overlay(alignment: .top) { Rectangle().fill(bone.opacity(0.14)).frame(height: 1) }
        .environment(\.colorScheme, .dark)
    }
}
