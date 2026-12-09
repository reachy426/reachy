import SwiftUI

struct OverviewView: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    let openStage: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                stageCard
                if !model.launchWithoutRobot {
                    connectionCard
                    interactionCard
                    telemetryCard
                    transcriptCard
                }
            }
            .padding(16)
        }
    }

    private var stageCard: some View {
        Card(title: locale.ui("对话舞台")) {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 8) {
                    Toggle(locale.ui("显示我的转录"), isOn: Binding(get: { model.showMyTranscript },
                                                         set: { model.showMyTranscript = $0 }))
                    Toggle(locale.ui("底部氛围光"), isOn: Binding(get: { model.showTranscriptGlow },
                                                      set: { model.showTranscriptGlow = $0 }))
                        .help(locale.ui("仅在舞台显示你的转录时亮起"))
                }
                .toggleStyle(.switch).controlSize(.small)
                Spacer()
                if model.demo.running {
                    Button(locale.ui("停止演示")) { model.demo.stop() }
                } else {
                    Button(locale.ui("播放本机演示")) {
                        model.demo.start()
                        openStage()
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(model.session.active)
                }
            }
            if let message = model.demo.failure {
                Label(message, systemImage: "exclamationmark.circle").consoleFont(12)
            }
        }
    }

    private var connectionCard: some View {
        Card(title: locale.ui("连接"),
             subtitle: model.state.map {
                 "daemon \($0.daemonLine) · serial \($0.serial)\($0.fake ? " · " + locale.ui("演示替身") : "")"
             }) {
            HStack(alignment: .top, spacing: 16) {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(Array(model.stageTrail.enumerated()), id: \.offset) { index, stage in
                        HStack(spacing: 6) {
                            Image(systemName: index == model.stageTrail.count - 1
                                  ? "circle.inset.filled" : "checkmark.circle")
                                .foregroundStyle(index == model.stageTrail.count - 1 ? .teal : .secondary)
                                .font(.caption2)
                            Text(stage).consoleFont(12).monospacedDigit()
                        }
                    }
                    if model.stageTrail.isEmpty {
                        Text(locale.ui("尚未开始连接")).consoleFont(12).foregroundStyle(.secondary)
                    }
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 8) {
                    Button(locale.ui("重新连接")) { Task { await model.connect() } }
                    Button(locale.ui("重启后端")) { Task { await model.restartBridge() } }
                        .buttonStyle(.link)
                    if let version = model.state?.version {
                        Text("bridge \(version)").consoleFont(12).foregroundStyle(.secondary)
                    }
                }
            }
            if let error = model.state?.hardwareError, !error.isEmpty {
                Text(error).font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private var interactionCard: some View {
        @Bindable var model = model
        return Card(title: locale.ui("互动"), subtitle: locale.ui("voice = 完整对话；walle = 拟声桌面宠物")) {
            Picker(locale.ui("后端启动时"), selection: $model.interactionStartup) {
                ForEach(InteractionStartup.allCases) { choice in Text(locale.ui(choice.title)).tag(choice) }
            }
            if model.interactionStartup == .includingLive {
                Text(locale.ui("千问 Live 自动开始后会上传麦克风音频并计费；设备断开后不会自动重连。"))
                    .font(.caption).foregroundStyle(.secondary)
            }
            HStack(spacing: 12) {
                Picker(locale.ui("模式"), selection: Binding(
                    get: { model.lastMode },
                    set: { model.lastMode = $0 }
                )) {
                    Text(locale.ui("语音对话")).tag("voice")
                    Text(locale.ui("WALL·E 拟声")).tag("walle")
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 300)

                Button(model.session.active ? locale.ui("切换模式") : locale.ui("开始互动")) {
                    Task {
                        if await model.startSession(), model.session.active { openStage() }
                    }
                }
                .buttonStyle(.borderedProminent)
                .disabled(model.client == nil || model.sessionStarting ||
                          (model.session.active && model.session.mode == model.lastMode))

                Button(locale.ui("停止并归位")) { Task { await model.stopSession() } }
                    .disabled(model.client == nil || (!model.session.active && !model.sessionStarting &&
                              !model.audioWaiting))

                Spacer()
                MetricGrid(rows: [(locale.ui("会话状态"), model.session.state),
                                  (locale.ui("模式"), model.session.mode ?? "—")])
            }
            if let issue = model.audioIssue {
                Text(locale.ui(issue)).font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private var telemetryCard: some View {
        Card(title: locale.ui("遥测"), subtitle: locale.ui("后端每秒推送")) {
            MetricGrid(rows: [
                (locale.ui("麦克风 RMS"), String(format: "%.3f", model.session.rms)),
                ("TTS", model.session.ttsReady ? locale.ui("就绪") : locale.ui("未加载")),
                (locale.ui("对话引擎"), model.session.llmEngine ?? "—"),
                (locale.ui("声线 FX"), model.session.fx ?? "—"),
                (locale.ui("听歌模式"), model.session.music ? locale.ui("开") : locale.ui("关")),
                (locale.ui("律动部位"), model.session.moveParts.joined(separator: ",") ),
                (locale.ui("视觉"), model.session.vision ? locale.ui("可用") : locale.ui("不可用")),
                (locale.ui("离线"), model.offline ? locale.ui("是") : locale.ui("否")),
            ])
            if let line = model.musicLine.nonEmpty {
                Text(line).consoleFont(12).monospacedDigit().foregroundStyle(.secondary)
                    .textSelection(.enabled)
            }
        }
    }

    private var transcriptCard: some View {
        Card(title: locale.ui("最新对话"), subtitle: locale.ui("完整记录写入 dialogue.jsonl")) {
            if model.transcript.isEmpty {
                Text(locale.ui("还没有对话。开始互动后，这里会显示识别文本与回复。"))
                    .consoleFont(14).foregroundStyle(.secondary)
            } else {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(Array(model.transcript.suffix(8).enumerated()), id: \.offset) { _, row in
                        TranscriptLine(role: row.role, text: row.text)
                    }
                }
            }
        }
    }
}

struct TranscriptLine: View {
    @Environment(\.locale) private var locale
    let role: String
    let text: String

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Text(role == "user" ? locale.ui("你") : locale.ui("瑞"))
                .consoleFont(12, medium: true)
                .frame(width: 22, alignment: .leading)
                .foregroundStyle(role == "user" ? .secondary : .primary)
            Text(text).consoleFont(14).textSelection(.enabled)
        }
    }
}

extension BridgeState {
    var daemonLine: String {
        "\(daemon.host):\(daemon.port)" + (daemon.reachable ? " ✓" : " ✗")
    }
}
