import SwiftUI

struct OverviewView: View {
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
        Card(title: "对话舞台") {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 8) {
                    Toggle("显示我的转录", isOn: Binding(get: { model.showMyTranscript },
                                                         set: { model.showMyTranscript = $0 }))
                    Toggle("底部氛围光", isOn: Binding(get: { model.showTranscriptGlow },
                                                      set: { model.showTranscriptGlow = $0 }))
                        .help("仅在舞台显示你的转录时亮起")
                }
                .toggleStyle(.switch).controlSize(.small)
                Spacer()
                if model.demo.running {
                    Button("停止演示") { model.demo.stop() }
                } else {
                    Button("播放本机演示") {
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
        Card(title: "连接",
             subtitle: model.state.map {
                 "daemon \($0.daemonLine) · serial \($0.serial)\($0.fake ? " · 演示替身" : "")"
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
                        Text("尚未开始连接").consoleFont(12).foregroundStyle(.secondary)
                    }
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 8) {
                    Button("重新连接") { Task { await model.connect() } }
                    Button("重启后端") { Task { await model.restartBridge() } }
                        .buttonStyle(.link)
                    if let version = model.state?.version {
                        Text("bridge \(version)").consoleFont(12).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }

    private var interactionCard: some View {
        Card(title: "互动", subtitle: "voice = 完整对话；walle = 拟声桌面宠物") {
            HStack(spacing: 12) {
                Picker("模式", selection: Binding(
                    get: { model.lastMode },
                    set: { model.lastMode = $0 }
                )) {
                    Text("语音对话").tag("voice")
                    Text("WALL·E 拟声").tag("walle")
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 300)

                Button(model.session.active ? "重启互动" : "开始互动") {
                    Task {
                        await model.startSession()
                        if model.session.active { openStage() }
                    }
                }
                .buttonStyle(.borderedProminent)
                .disabled(!model.connected && !model.session.active)

                Button("停止并归位") { Task { await model.stopSession() } }
                    .disabled(!model.session.active)

                Spacer()
                MetricGrid(rows: [("会话状态", model.session.state),
                                  ("模式", model.session.mode ?? "—")])
            }
        }
    }

    private var telemetryCard: some View {
        Card(title: "遥测", subtitle: "后端每秒推送") {
            MetricGrid(rows: [
                ("麦克风 RMS", String(format: "%.3f", model.session.rms)),
                ("TTS", model.session.ttsReady ? "就绪" : "未加载"),
                ("对话引擎", model.session.llmEngine ?? "—"),
                ("声线 FX", model.session.fx ?? "—"),
                ("听歌模式", model.session.music ? "开" : "关"),
                ("律动部位", model.session.moveParts.joined(separator: ",") ),
                ("视觉", model.session.vision ? "可用" : "不可用"),
                ("离线", model.offline ? "是" : "否"),
            ])
            if let line = model.musicLine.nonEmpty {
                Text(line).consoleFont(12).monospacedDigit().foregroundStyle(.secondary)
                    .textSelection(.enabled)
            }
        }
    }

    private var transcriptCard: some View {
        Card(title: "最新对话", subtitle: "完整记录写入 dialogue.jsonl") {
            if model.transcript.isEmpty {
                Text("还没有对话。开始互动后，这里会显示识别文本与回复。")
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
    let role: String
    let text: String

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Text(role == "user" ? "你" : "瑞")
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
