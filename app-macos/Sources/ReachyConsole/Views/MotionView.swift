import SwiftUI

struct MotionView: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    @State private var query = ""
    @State private var looping = false
    @State private var lastPlayed = ""

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HStack(spacing: 10) {
                    TextField(locale.ui("搜索表情 / 舞蹈 / 描述"), text: $query)
                        .textFieldStyle(.roundedBorder)
                        .frame(maxWidth: 320)
                    Toggle(locale.ui("循环播放"), isOn: $looping).toggleStyle(.checkbox)
                    if let name = lastPlayed.nonEmpty {
                        Text(locale.message("最近：\(name)")).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    if !model.session.active {
                        Text(locale.ui("开始互动后可播放")).font(.caption).foregroundStyle(.orange)
                    } else if !model.canPlayMotorMoves {
                        Text(locale.ui("连接真机并开始互动后可播放动作"))
                            .font(.caption).foregroundStyle(.orange)
                    }
                }
                libraryCard(locale.ui("表情库"), moves: model.library?.emotions ?? [], kind: "emotion")
                libraryCard(locale.ui("舞蹈库"), moves: model.library?.dances ?? [], kind: "dance")
                walleCard
            }
            .padding(16)
        }
    }

    private func libraryCard(_ title: String, moves: [Move], kind: String) -> some View {
        let filtered = moves.filter { row in
            query.isEmpty || row.name.localizedCaseInsensitiveContains(query)
                || row.description.localizedCaseInsensitiveContains(query)
        }
        return Card(title: title, subtitle: locale.message("\(moves.count) 条 · 点击播放，播完自动交还 mixer")) {
            if filtered.isEmpty {
                Text(locale.ui("没有匹配条目")).consoleFont(14).foregroundStyle(.secondary)
            } else {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 210), spacing: 8)],
                          alignment: .leading, spacing: 8) {
                    ForEach(filtered) { move in
                        Button {
                            Task {
                                if await model.play(kind: kind, name: move.name) { lastPlayed = move.name }
                            }
                        } label: {
                            VStack(alignment: .leading, spacing: 3) {
                                HStack {
                                    Text(move.name).consoleFont(14, medium: true)
                                    Spacer()
                                    if move.cached == false {
                                        Image(systemName: "arrow.down.circle")
                                            .font(.caption2).foregroundStyle(.secondary)
                                            .help(locale.ui("尚未缓存，播放时需联网下载一次"))
                                    }
                                }
                                Text(move.description)
                                    .consoleFont(12)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(2)
                                if let duration = move.durationS {
                                    Text(String(format: "%.1fs", duration))
                                        .consoleFont(12).monospacedDigit()
                                        .foregroundStyle(.tertiary)
                                }
                            }
                            .frame(maxWidth: .infinity, minHeight: 68, alignment: .topLeading)
                            .padding(9)
                            .background(.quaternary.opacity(0.32),
                                        in: RoundedRectangle(cornerRadius: 10))
                        }
                        .buttonStyle(.plain)
                        .disabled(!model.canPlayMotorMoves)
                    }
                }
            }
        }
    }

    private var walleCard: some View {
        Card(title: locale.ui("WALL·E 拟声动作"), subtitle: locale.ui("程序化合成：机械起势音 + 姿态跟随，无需素材")) {
            HStack(spacing: 8) {
                ForEach(model.library?.walle ?? [], id: \.self) { name in
                    Button(name) {
                        Task {
                            if await model.play(kind: "walle", name: name) { lastPlayed = name }
                        }
                    }
                    .buttonStyle(.bordered)
                    .disabled(!model.session.active)
                }
                Spacer()
            }
        }
    }
}
