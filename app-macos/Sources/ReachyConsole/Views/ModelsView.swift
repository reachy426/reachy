import SwiftUI

struct ModelsView: View {
    @Environment(AppModel.self) private var model
    @State private var draft: [String: String?] = [:]

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    offlineCard
                    routingCard
                    SettingsSection(groups: ["brain", "vlm"], draft: $draft)
                }
                .padding(16)
            }
            SettingsApplyBar(draft: $draft)
        }
    }

    private var offlineCard: some View {
        Card(title: "离线模式", subtitle: "切断外部请求：搜索、云端 VLM、Spotify 元数据、Live 实验") {
            HStack(spacing: 12) {
                Toggle("全局离线", isOn: Binding(
                    get: { model.offline },
                    set: { enabled in Task { await model.setOffline(enabled) } }
                )).toggleStyle(.switch)
                Text(model.offline
                     ? "已开启：本地 STT / TTS / LLM 与已缓存动作库照常可用"
                     : "关闭：按下面的路由决定云端还是本地")
                    .consoleFont(12)
                    .foregroundStyle(model.offline ? .orange : .secondary)
                Spacer()
            }
        }
    }

    private var routingCard: some View {
        Card(title: "当前路由", subtitle: "改完点底部「应用」；LLM 相关项会要求重启对话脑") {
            MetricGrid(rows: [
                ("对话引擎", model.session.llmEngine ?? "—"),
                ("LLM_MODE", catalogValue("LLM_MODE")),
                ("本地端点", catalogValue("LLM_BASE_URL")),
                ("云端模型", catalogValue("DEEPSEEK_MODEL")),
                ("VLM 端点", catalogValue("VLM_BASE_URL")),
                ("VLM 模型", catalogValue("VLM_MODEL").isEmpty ? "自动探测" : catalogValue("VLM_MODEL")),
                ("搜索", catalogValue("WEB_SEARCH_ENABLED") == "1" ? "开" : "关"),
                ("DeepSeek Key", model.secrets["DEEPSEEK_API_KEY"] == nil ? "未设置" : "已设置"),
            ])
        }
    }

    private func catalogValue(_ env: String) -> String {
        model.settings?.items.first { $0.env == env }?.value.display ?? "—"
    }
}

struct VisionView: View {
    @Environment(AppModel.self) private var model
    @State private var draft: [String: String?] = [:]
    @State private var snapshot: NSImage?
    @State private var snapshotError: String?

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Card(title: "单帧抓拍",
                         subtitle: "只在点按钮时开一次采集会话，不与被跟踪链路长期抢相机") {
                        HStack(alignment: .top, spacing: 14) {
                            Group {
                                if let snapshot {
                                    Image(nsImage: snapshot)
                                        .resizable()
                                        .scaledToFit()
                                        .frame(maxWidth: 360, maxHeight: 260)
                                        .clipShape(RoundedRectangle(cornerRadius: 8))
                                } else {
                                    RoundedRectangle(cornerRadius: 8)
                                        .fill(.quaternary.opacity(0.32))
                                        .frame(width: 320, height: 220)
                                        .overlay(Text(snapshotError ?? "还没有抓拍")
                                            .consoleFont(12)
                                            .foregroundStyle(.secondary)
                                            .padding(8))
                                }
                            }
                            VStack(alignment: .leading, spacing: 8) {
                                Button("抓一张") { Task { await capture() } }
                                Text("相机关键字：\(model.state.map { _ in "" } ?? "")")
                                    .hidden()
                            }
                            Spacer()
                        }
                    }
                    SettingsSection(groups: ["vision", "presence"], draft: $draft)
                }
                .padding(16)
            }
            SettingsApplyBar(draft: $draft)
        }
    }

    private func capture() async {
        guard let client = model.client else { return }
        snapshotError = nil
        struct Reply: Codable { var jpeg: String; var bytes: Int }
        do {
            let reply = try await client.post("/api/vision/snapshot", as: Reply.self)
            if let data = Data(base64Encoded: reply.jpeg), let image = NSImage(data: data) {
                snapshot = image
            } else {
                snapshotError = "画面解码失败"
            }
        } catch {
            snapshotError = (error as? LocalizedError)?.errorDescription ?? "抓拍失败"
        }
    }
}
