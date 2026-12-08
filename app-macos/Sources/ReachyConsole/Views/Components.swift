import SwiftUI

/// 工作面板仅保留连接与急停；高频遥测放进设备概览。
struct StatusBar: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    private var accent: Color { ConsolePalette(dark: scheme == .dark).accent }

    var body: some View {
        HStack(spacing: 14) {
            Circle()
                .fill(model.connected ? accent : Color.secondary.opacity(0.4))
                .frame(width: 8, height: 8)
            Text(model.state?.fake == true ? "演示替身" : model.connected ? "Lite 已连接" : "Lite 未连接")
                .consoleFont(12, medium: true)
            if let mode = model.session.mode {
                Text(mode == "voice" ? "语音对话" : "桌面宠物")
                    .consoleFont(12).foregroundStyle(.secondary)
            }
            if model.offline {
                Label("离线", systemImage: "wifi.slash").consoleFont(12)
                    .padding(.horizontal, 6).padding(.vertical, 2)
                    .background(.orange.opacity(0.16), in: Capsule())
            }
            Spacer()
            if model.session.music {
                Label("听歌", systemImage: "music.note").consoleFont(12).foregroundStyle(accent)
            }
            Button {
                Task { await model.panic() }
            } label: {
                Label("急停", systemImage: "hand.raised.fill")
            }
            .buttonStyle(.borderedProminent)
            .tint(.red)
            .help("取消动作、静音并回中立位（⌘.）")
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .background(.bar)
    }

}

struct Card<Content: View>: View {
    let title: String
    var subtitle: String?
    @ViewBuilder var content: Content
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).consoleFont(17, medium: true, relativeTo: .headline)
                    .accessibilityAddTraits(.isHeader)
                if let subtitle { Text(subtitle).consoleFont(12).foregroundStyle(.secondary) }
            }
            content
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(ConsolePalette(dark: scheme == .dark).panel, in: RoundedRectangle(cornerRadius: 12))
    }
}

struct MetricGrid: View {
    let rows: [(String, String)]

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 130), alignment: .leading)],
                  alignment: .leading, spacing: 8) {
            ForEach(rows, id: \.0) { row in
                VStack(alignment: .leading, spacing: 1) {
                    Text(row.0).consoleFont(12).foregroundStyle(.secondary)
                    Text(row.1).consoleFont(14, medium: true).monospacedDigit()
                }
            }
        }
    }
}
