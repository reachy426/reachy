import SwiftUI

/// 工作面板仅保留连接与急停；高频遥测放进设备概览。
struct StatusBar: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    private var localDemo: Bool { model.launchWithoutRobot || model.demo.running }

    var body: some View {
        HStack(spacing: 12) {
            stateDots
            Text(localDemo ? locale.ui("本机演示 · 不使用麦克风") :
                 model.state?.fake == true ? locale.ui("演示替身") : model.connected ? locale.ui("Lite 已连接") : locale.ui("Lite 未连接"))
                .consoleFont(13)
            if let mode = model.session.mode {
                Text(mode == "voice" ? locale.ui("语音对话") : locale.ui("桌面宠物"))
                    .consoleFont(12).foregroundStyle(.secondary)
            }
            if model.offline {
                Label(locale.ui("离线"), systemImage: "wifi.slash").consoleFont(12)
                    .padding(.horizontal, 6).padding(.vertical, 2)
                    .background(.orange.opacity(0.16), in: Capsule())
            }
            Spacer()
            if model.session.music {
                Label(locale.ui("听歌"), systemImage: "music.note").consoleFont(12).foregroundStyle(ConsolePalette.muted)
            }
            Button {
                Task { await model.panic() }
            } label: {
                Label(locale.ui("急停"), systemImage: "hand.raised.fill")
            }
            .buttonStyle(.borderedProminent)
            .tint(.red)
            .help("\(locale.ui("取消动作、静音并回中立位")) (\(model.shortcuts[.panic].display))")
        }
    }

    private var stateDots: some View {
        Canvas { context, _ in
            for index in 0..<9 {
                let illuminated = localDemo ? index.isMultiple(of: 2) : model.connected
                let dot = CGRect(x: (index % 3) * 4, y: (index / 3) * 4, width: 2, height: 2)
                context.fill(Path(ellipseIn: dot), with: .color(ConsolePalette.ink.opacity(illuminated ? 0.92 : 0.32)))
            }
        }
        .frame(width: 10, height: 10)
        .accessibilityHidden(true)
    }
}

struct Card<Content: View>: View {
    let title: String
    var subtitle: String?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text(title).consoleFont(19, medium: true, relativeTo: .headline)
                    .accessibilityAddTraits(.isHeader)
                if let subtitle {
                    Text(subtitle).consoleFont(13).foregroundStyle(ConsolePalette.muted)
                }
            }
            content
        }
        .padding(.vertical, 9)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct SettingsSubgroup<Content: View>: View {
    let title: String
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).consoleFont(12, medium: true).foregroundStyle(ConsolePalette.muted)
                .accessibilityAddTraits(.isHeader)
            content
        }
    }
}

struct ErrorBanner: View {
    @Environment(\.locale) private var locale
    let message: String
    let dismiss: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
            Text(locale.ui(message)).consoleFont(14).textSelection(.enabled)
            Spacer()
            Button(locale.ui("关闭"), action: dismiss).buttonStyle(.link)
        }
        .padding(12)
        .background(.orange.opacity(0.12))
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
