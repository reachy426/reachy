import SwiftUI

nonisolated enum AudioTapStatus: String {
    case requesting, streaming, silent, unavailable

    var message: String {
        switch self {
        case .requesting: "等待 Tap 音频。首次抓音时，请允许 macOS 的系统音频录制请求。"
        case .streaming: "Tap 正在接收播放器音频。"
        case .silent: "Tap 未收到有效音频。如果正在本机播放，请检查系统音频录制权限。"
        case .unavailable: "Tap 未就绪。请打开本机 Spotify 或音乐 App，并检查系统音频录制权限。"
        }
    }
}

struct MusicView: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    private var accent: Color { ConsolePalette.accent }
    @State private var draft: [String: String?] = [:]
    @State private var lockedPreset: String?

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    statusCard
                    presetsCard
                    SettingsSection(groups: ["music"], draft: $draft)
                    DisclosureGroup(locale.ui("鼓点调试")) {
                        SettingsSection(groups: ["drums"], draft: $draft)
                        Button(locale.ui("打开鼓点调试台")) {
                            if let url = URL(string: "http://127.0.0.1:8765") { NSWorkspace.shared.open(url) }
                        }
                        .help(locale.ui("启用调试台后重启后端。"))
                    }
                }
                .padding(16)
            }
            SettingsApplyBar(draft: $draft)
        }
    }

    private var statusCard: some View {
        Card(title: locale.ui("播放状态"), subtitle: model.musicLine.isEmpty
             ? locale.ui("播放音乐时按元数据自动进入；也可手动开启") : model.musicLine) {
            Text(locale.ui("听歌时可打字聊天。语音默认只显示字幕和执行播放指令；输入「听歌时也跟我聊天」可临时开启语音对话。"))
                .font(.caption).foregroundStyle(.secondary)
            HStack(spacing: 12) {
                Toggle(locale.ui("听歌模式"), isOn: Binding(
                    get: { model.session.music },
                    set: { enabled in Task { await model.setMusic(enabled: enabled) } }
                )).toggleStyle(.switch)
                Text(locale.message("律动部位：\(model.session.moveParts.joined(separator: "、") )"))
                    .font(.caption).foregroundStyle(.secondary)
                if let preset = lockedPreset {
                    Text(locale.message("手动锁定曲风：\(preset)")).consoleFont(12, medium: true).foregroundStyle(accent)
                    Button(locale.ui("恢复自动")) {
                        lockedPreset = nil
                        Task { await model.setMusic(enabled: model.session.music) }
                    }.buttonStyle(.link)
                }
                Spacer()
            }
            if let status = model.tapStatus {
                Text(locale.ui(status.message)).font(.caption).foregroundStyle(.secondary)
                if status != .streaming {
                    Button(locale.ui("打开系统音频录制权限")) {
                        let pane = if #available(macOS 26, *) { "Privacy_AudioCapture" } else { "Privacy_ScreenCapture" }
                        if let url = URL(string: "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?\(pane)") {
                            NSWorkspace.shared.open(url)
                        }
                    }
                    .buttonStyle(.link)
                }
            }
        }
    }

    private var presetsCard: some View {
        Card(title: locale.ui("曲风预设"), subtitle: locale.ui("点击锁定该曲风；切歌也保持，直到点「恢复自动」")) {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 116), spacing: 8)],
                      alignment: .leading, spacing: 8) {
                ForEach((model.library?.music.keys.sorted() ?? []), id: \.self) { name in
                    Button {
                        lockedPreset = name
                        Task {
                            if !model.session.music { await model.setMusic(enabled: true) }
                            await model.setMusic(enabled: true, preset: name)
                        }
                    } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(name).consoleFont(14, medium: true)
                            Text(presetSummary(name)).consoleFont(12)
                                .foregroundStyle(.secondary).lineLimit(1)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(9)
                        .contentShape(Capsule())
                        .selectionBubble(lockedPreset == name)
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(lockedPreset == name ? .isSelected : [])
                }
            }
        }
    }

    private func presetSummary(_ name: String) -> String {
        guard let preset = model.library?.music[name] else { return "" }
        let sway = preset["sway"]?.double.map { String(format: "sway %.2f", $0) } ?? ""
        let pitch = preset["pitch"]?.double.map { String(format: "pitch %.1f°", $0) } ?? ""
        return [sway, pitch].filter { !$0.isEmpty }.joined(separator: " · ")
    }
}
