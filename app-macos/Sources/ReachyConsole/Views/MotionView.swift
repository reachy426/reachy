import SwiftUI

struct MotionView: View {
    @Environment(AppModel.self) private var model
    @State private var query = ""
    @State private var looping = false
    @State private var lastPlayed = ""

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HStack(spacing: 10) {
                    TextField("搜索表情 / 舞蹈 / 描述", text: $query)
                        .textFieldStyle(.roundedBorder)
                        .frame(maxWidth: 320)
                    Toggle("循环播放", isOn: $looping).toggleStyle(.checkbox)
                    if let name = lastPlayed.nonEmpty {
                        Text("最近：\(name)").font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    if !model.session.active {
                        Text("开始互动后可播放").font(.caption).foregroundStyle(.orange)
                    }
                }
                libraryCard("表情库", moves: model.library?.emotions ?? [], kind: "emotion")
                libraryCard("舞蹈库", moves: model.library?.dances ?? [], kind: "dance")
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
        return Card(title: title, subtitle: "\(moves.count) 条 · 点击播放，播完自动交还 mixer") {
            if filtered.isEmpty {
                Text("没有匹配条目").font(.callout).foregroundStyle(.secondary)
            } else {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 210), spacing: 8)],
                          alignment: .leading, spacing: 8) {
                    ForEach(filtered) { move in
                        Button {
                            lastPlayed = move.name
                            Task { await model.play(kind: kind, name: move.name) }
                        } label: {
                            VStack(alignment: .leading, spacing: 3) {
                                HStack {
                                    Text(move.name).font(.callout.weight(.medium))
                                    Spacer()
                                    if move.cached == false {
                                        Image(systemName: "arrow.down.circle")
                                            .font(.caption2).foregroundStyle(.secondary)
                                            .help("尚未缓存，播放时需联网下载一次")
                                    }
                                }
                                Text(move.description)
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(2)
                                if let duration = move.durationS {
                                    Text(String(format: "%.1fs", duration))
                                        .font(.caption2.monospacedDigit())
                                        .foregroundStyle(.tertiary)
                                }
                            }
                            .frame(maxWidth: .infinity, minHeight: 68, alignment: .topLeading)
                            .padding(9)
                            .background(.quaternary.opacity(0.32),
                                        in: RoundedRectangle(cornerRadius: 10))
                        }
                        .buttonStyle(.plain)
                        .disabled(!model.session.active)
                    }
                }
            }
        }
    }

    private var walleCard: some View {
        Card(title: "WALL·E 拟声动作", subtitle: "程序化合成：机械起势音 + 姿态跟随，无需素材") {
            HStack(spacing: 8) {
                ForEach(model.library?.walle ?? [], id: \.self) { name in
                    Button(name) {
                        lastPlayed = name
                        Task { await model.play(kind: "walle", name: name) }
                    }
                    .buttonStyle(.bordered)
                    .disabled(!model.session.active)
                }
                Spacer()
            }
        }
    }
}
