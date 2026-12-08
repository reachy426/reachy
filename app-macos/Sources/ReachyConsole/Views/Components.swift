import SwiftUI

/// 顶部常驻状态条：阶段、模式、遥测、离线徽标、急停。
struct StatusBar: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        HStack(spacing: 14) {
            Circle()
                .fill(model.connected ? Color.teal : Color.secondary.opacity(0.4))
                .frame(width: 8, height: 8)
            Text(model.stage).font(.caption.monospaced())
            Text(stateLine)
                .font(.caption)
                .foregroundStyle(.secondary)
            if model.offline {
                Label("离线", systemImage: "wifi.slash").font(.caption2)
                    .padding(.horizontal, 6).padding(.vertical, 2)
                    .background(.orange.opacity(0.16), in: Capsule())
            }
            Spacer()
            metric("RMS", String(format: "%.3f", model.session.rms))
            metric("TTS", model.session.ttsReady ? "就绪" : "—")
            metric("视觉", model.session.vision ? "开" : "关")
            if model.session.music {
                Label("听歌", systemImage: "music.note").font(.caption2).foregroundStyle(.teal)
            }
            Button {
                Task { await model.panic() }
            } label: {
                Label("急停", systemImage: "hand.raised.fill")
            }
            .buttonStyle(.borderedProminent)
            .tint(.red)
            .keyboardShortcut(".", modifiers: .command)
            .help("取消动作、静音并回中立位（⌘.）")
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .background(.bar)
    }

    private var stateLine: String {
        guard let state = model.state else { return "—" }
        return "\(state.session?.mode ?? "—") · \(state.session?.state ?? "—")"
    }

    private func metric(_ label: String, _ value: String) -> some View {
        HStack(spacing: 4) {
            Text(label).font(.caption2).foregroundStyle(.secondary)
            Text(value).font(.caption.monospacedDigit())
        }
    }
}

struct Card<Content: View>: View {
    let title: String
    var subtitle: String?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.headline)
                if let subtitle { Text(subtitle).font(.caption).foregroundStyle(.secondary) }
            }
            content
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.quaternary.opacity(0.28), in: RoundedRectangle(cornerRadius: 12))
    }
}

struct MetricGrid: View {
    let rows: [(String, String)]

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 130), alignment: .leading)],
                  alignment: .leading, spacing: 8) {
            ForEach(rows, id: \.0) { row in
                VStack(alignment: .leading, spacing: 1) {
                    Text(row.0).font(.caption2).foregroundStyle(.secondary)
                    Text(row.1).font(.callout.monospacedDigit())
                }
            }
        }
    }
}
