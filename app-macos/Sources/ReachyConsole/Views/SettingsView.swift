import Security
import SwiftUI

struct SettingsView: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    @State private var draft: [String: String?] = [:]
    @State private var secrets: [String: String] = [:]
    @State private var savedSecrets: [String: String] = [:]
    @State private var secretErrors: [String: OSStatus] = [:]
    @State private var saved = false

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    MediaSettings(draft: $draft)
                    runtimeCard
                    if BridgeProcess.testRepo == nil { secretsCard }
                    if let patch = model.lastPatch, patch.written?.isEmpty == false || !patch.needsRestart.isEmpty {
                        let wrote = patch.written?.isEmpty == false
                        Card(title: locale.ui(wrote ? "上次写入" : "设置状态"),
                             subtitle: wrote ? locale.ui("只显示真正变化的键；写入前会保留注释") : "") {
                            VStack(alignment: .leading, spacing: 3) {
                                ForEach(patch.written ?? [], id: \.key) { row in
                                    let before = row.before ?? locale.ui("空")
                                    let after = row.after ?? locale.ui("注释掉")
                                    Text("\(row.key): \(before) → \(after)")
                                        .consoleFont(12).monospacedDigit()
                                        .textSelection(.enabled)
                                }
                                if patch.restartQueued == true {
                                    Text(locale.ui("已请求重启会话")).consoleFont(12)
                                }
                                let pending = patch.needsRestart.filter { patch.restartQueued != true || $0 == "process" }
                                if !pending.isEmpty {
                                    let labels = pending.map { $0 == "process" ? locale.ui("重启后端") : $0 }
                                    Text(locale.message("需要重启：\(labels.joined(separator: ", "))")).consoleFont(12)
                                }
                            }
                        }
                    }
                    if model.settings?.items.isEmpty == false {
                        DisclosureGroup(locale.ui("高级参数")) {
                            SettingsSection(groups: ["conn", "tts_provider", "voice", "stt", "brain", "vlm",
                                                     "vision", "music", "drums", "presence"], draft: $draft)
                        }
                    }
                    VersionsView()
                }
                .padding(16)
            }
            SettingsApplyBar(draft: $draft)
        }
        .onAppear {
            guard BridgeProcess.testRepo == nil else { return }
            secrets = model.secrets
            savedSecrets = secrets
            secretErrors = [:]
            saved = false
        }
    }

    private var runtimeCard: some View {
        Card(title: locale.ui("本机运行位置"), subtitle: locale.ui("改动后在「重启后端」生效；握手令牌只写在 0600 临时文件")) {
            VStack(spacing: 8) {
                field(locale.ui("Python 解释器（含 reachy_mini）"), text: Binding(
                    get: { model.pythonPath },
                    set: { model.pythonPath = $0 }
                ))
                field(locale.ui("仓库根目录"), text: Binding(
                    get: { BridgeProcess.testRepo ?? model.repoPath },
                    set: { model.repoPath = $0 }
                ))
                .disabled(BridgeProcess.testRepo != nil)
                HStack(spacing: 8) {
                    Text(locale.ui("Lite 串口")).consoleFont(12).frame(width: 210, alignment: .leading)
                    TextField("auto", text: Binding(
                        get: { model.serial },
                        set: { model.serial = $0 }
                    )).textFieldStyle(.roundedBorder).frame(width: 160)
                        .disabled(BridgeProcess.testRepo != nil)
                    Toggle(locale.ui("演示替身（不连真机）"), isOn: Binding(
                        get: { BridgeProcess.testRepo != nil || model.demoMode },
                        set: { model.demoMode = $0 }
                    )).toggleStyle(.checkbox).font(.caption)
                    .disabled(BridgeProcess.testRepo != nil)
                    Spacer()
                    Button(locale.ui("重启后端")) { Task { await model.restartBridge() } }
                }
                HStack {
                    Text(locale.ui("二进制检查")).consoleFont(12).frame(width: 210, alignment: .leading)
                    Text(FileManager.default.isExecutableFile(atPath: model.pythonPath)
                         ? locale.ui("解释器可执行") : locale.ui("解释器不存在"))
                        .font(.caption)
                        .foregroundStyle(FileManager.default.isExecutableFile(atPath: model.pythonPath)
                                         ? .teal : .red)
                    Text(FileManager.default.fileExists(atPath: (BridgeProcess.testRepo ?? model.repoPath) + "/app/bridge.py")
                         ? locale.ui("· 仓库含 app/bridge.py") : locale.ui("· 仓库路径可疑"))
                        .font(.caption).foregroundStyle(.secondary)
                    Spacer()
                }
            }
        }
    }

    private var secretsCard: some View {
        Card(title: locale.ui("密钥（macOS 钥匙串）"),
             subtitle: locale.ui("只作为子进程环境变量注入，不写入 .env、日志或事件流；改动后重启后端")) {
            VStack(spacing: 6) {
                ForEach(Keychain.keys, id: \.self) { key in
                    HStack(spacing: 8) {
                        Text(key).consoleFont(12).frame(width: 180, alignment: .leading)
                        SecureField(locale.ui("留空表示不设置"), text: Binding(
                            get: { secrets[key] ?? "" },
                            set: {
                                secrets[key] = $0
                                secretErrors[key] = nil
                                saved = false
                            }
                        )).textFieldStyle(.roundedBorder)
                    }
                    if let status = secretErrors[key] {
                        Text(locale.message("无法保存 \(key) 到钥匙串（\(status)），请重试。"))
                            .consoleFont(12).foregroundStyle(.orange)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                HStack {
                    Spacer()
                    if saved { Text(locale.ui("已保存到钥匙串")).consoleFont(12) }
                    Button(locale.ui("保存密钥"), action: saveSecrets)
                        .disabled(!secrets.contains { $0.value != (savedSecrets[$0.key] ?? "") })
                }
            }
        }
    }

    private func saveSecrets() {
        let changed = secrets.filter { $0.value != (savedSecrets[$0.key] ?? "") }
        secretErrors = model.saveSecrets(changed)
        for (key, value) in changed where secretErrors[key] == nil {
            savedSecrets[key] = value
        }
        saved = secretErrors.isEmpty
    }

    private func field(_ label: String, text: Binding<String>) -> some View {
        HStack(spacing: 8) {
            Text(label).consoleFont(12).frame(width: 210, alignment: .leading)
            TextField("", text: text).textFieldStyle(.roundedBorder)
        }
    }
}
