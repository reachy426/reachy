import SwiftUI

struct SettingsView: View {
    @Environment(AppModel.self) private var model
    @State private var draft: [String: String?] = [:]
    @State private var secrets: [String: String] = [:]
    @State private var saved = false

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    runtimeCard
                    secretsCard
                    if let patch = model.lastPatch, !patch.diff.isEmpty {
                        Card(title: "上次写入", subtitle: "只显示真正变化的键；写入前会保留注释") {
                            VStack(alignment: .leading, spacing: 3) {
                                ForEach(patch.diff, id: \.key) { row in
                                    Text("\(row.key): \(row.before ?? "(空)") → \(row.after ?? "(注释掉)")")
                                        .font(.caption.monospaced())
                                        .textSelection(.enabled)
                                }
                                if let restarted = patch.restarted, restarted {
                                    Text("相关子系统已重启").font(.caption).foregroundStyle(.teal)
                                }
                            }
                        }
                    }
                    SettingsSection(groups: ["conn", "voice", "stt", "brain", "vlm",
                                             "vision", "music", "drums", "presence"], draft: $draft)
                }
                .padding(16)
            }
            SettingsApplyBar(draft: $draft)
        }
        .onAppear {
            secrets = model.secrets
            for key in Keychain.keys where secrets[key] == nil { secrets[key] = "" }
        }
    }

    private var runtimeCard: some View {
        Card(title: "本机运行位置", subtitle: "改动后在「重启后端」生效；握手令牌只写在 0600 临时文件") {
            VStack(spacing: 8) {
                field("Python 解释器（含 reachy_mini）", text: Binding(
                    get: { model.pythonPath },
                    set: { model.pythonPath = $0 }
                ))
                field("仓库根目录", text: Binding(
                    get: { model.repoPath },
                    set: { model.repoPath = $0 }
                ))
                HStack(spacing: 8) {
                    Text("Lite 串口").font(.caption).frame(width: 210, alignment: .leading)
                    TextField("auto", text: Binding(
                        get: { model.serial },
                        set: { model.serial = $0 }
                    )).textFieldStyle(.roundedBorder).frame(width: 160)
                    Toggle("演示替身（不连真机）", isOn: Binding(
                        get: { model.demoMode },
                        set: { model.demoMode = $0 }
                    )).toggleStyle(.checkbox).font(.caption)
                    Spacer()
                    Button("重启后端") { Task { await model.restartBridge() } }
                }
                HStack {
                    Text("二进制检查").font(.caption).frame(width: 210, alignment: .leading)
                    Text(FileManager.default.isExecutableFile(atPath: model.pythonPath)
                         ? "解释器可执行" : "解释器不存在")
                        .font(.caption)
                        .foregroundStyle(FileManager.default.isExecutableFile(atPath: model.pythonPath)
                                         ? .teal : .red)
                    Text(FileManager.default.fileExists(atPath: model.repoPath + "/app/bridge.py")
                         ? "· 仓库含 app/bridge.py" : "· 仓库路径可疑")
                        .font(.caption).foregroundStyle(.secondary)
                    Spacer()
                }
            }
        }
    }

    private var secretsCard: some View {
        Card(title: "密钥（macOS 钥匙串）",
             subtitle: "只作为子进程环境变量注入，不写入 .env、日志或事件流；改动后重启后端") {
            VStack(spacing: 6) {
                ForEach(Keychain.keys, id: \.self) { key in
                    HStack(spacing: 8) {
                        Text(key).font(.caption.monospaced()).frame(width: 180, alignment: .leading)
                        SecureField("留空表示不设置", text: Binding(
                            get: { secrets[key] ?? "" },
                            set: { secrets[key] = $0 }
                        )).textFieldStyle(.roundedBorder)
                    }
                }
                HStack {
                    Spacer()
                    if saved { Text("已保存到钥匙串").font(.caption).foregroundStyle(.teal) }
                    Button("保存密钥") {
                        model.saveSecrets(secrets.filter { !$0.value.isEmpty })
                        saved = true
                    }
                }
            }
        }
    }

    private func field(_ label: String, text: Binding<String>) -> some View {
        HStack(spacing: 8) {
            Text(label).font(.caption).frame(width: 210, alignment: .leading)
            TextField("", text: text).textFieldStyle(.roundedBorder)
        }
    }
}
