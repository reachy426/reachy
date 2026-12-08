import SwiftUI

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
                    SettingsSection(groups: ["music", "drums"], draft: $draft)
                }
                .padding(16)
            }
            SettingsApplyBar(draft: $draft)
        }
    }

    private var statusCard: some View {
        Card(title: locale.ui("听歌模式"), subtitle: model.musicLine.isEmpty
             ? locale.ui("播放音乐时按元数据自动进入；也可手动开启") : model.musicLine) {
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
                Button(locale.ui("打开鼓点调试台")) {
                    if let url = URL(string: "http://127.0.0.1:8765") {
                        NSWorkspace.shared.open(url)
                    }
                }
                .help(locale.ui("需要 DRUM_DEBUG_UI=1（设置里打开后重启后端）"))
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
