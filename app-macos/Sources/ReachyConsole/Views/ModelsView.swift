import SwiftUI
import ImageIO

struct ModelsView: View {
    @Environment(\.locale) private var locale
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
        Card(title: locale.ui("离线模式"), subtitle: locale.ui("切断外部请求：搜索、云端 VLM、Spotify 元数据、Live 实验")) {
            HStack(spacing: 12) {
                Toggle(locale.ui("全局离线"), isOn: Binding(
                    get: { model.offline },
                    set: { enabled in Task { await model.setOffline(enabled) } }
                )).toggleStyle(.switch)
                Text(model.offline
                     ? locale.ui("已开启：本地 STT / TTS / LLM 与已缓存动作库照常可用")
                     : locale.ui("关闭：按下面的路由决定云端还是本地"))
                    .consoleFont(12)
                    .foregroundStyle(model.offline ? .orange : .secondary)
                Spacer()
            }
        }
    }

    private var routingCard: some View {
        Card(title: locale.ui("当前路由"), subtitle: locale.ui("改完点底部「应用」；LLM 相关项会要求重启对话脑")) {
            MetricGrid(rows: [
                (locale.ui("对话引擎"), model.session.llmEngine ?? "—"),
                ("LLM_MODE", catalogValue("LLM_MODE")),
                (locale.ui("本地端点"), catalogValue("LLM_BASE_URL")),
                (locale.ui("云端模型"), catalogValue("DEEPSEEK_MODEL")),
                (locale.ui("VLM 端点"), catalogValue("VLM_BASE_URL")),
                (locale.ui("VLM 模型"), catalogValue("VLM_MODEL").isEmpty ? locale.ui("自动探测") : catalogValue("VLM_MODEL")),
                (locale.ui("搜索"), catalogValue("WEB_SEARCH_ENABLED") == "1" ? locale.ui("开") : locale.ui("关")),
                ("DeepSeek Key", model.secrets["DEEPSEEK_API_KEY"] == nil ? locale.ui("未设置") : locale.ui("已设置")),
            ])
        }
    }

    private func catalogValue(_ env: String) -> String {
        model.settings?.items.first { $0.env == env }?.value.display ?? "—"
    }
}

struct VisionView: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    @State private var draft: [String: String?] = [:]
    @State private var snapshot: CGImage?
    @State private var snapshotError: String?
    @State private var capturing = false

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Card(title: locale.ui("单帧抓拍"),
                         subtitle: locale.ui("只在点按钮时开一次采集会话，不与被跟踪链路长期抢相机")) {
                        HStack(alignment: .top, spacing: 14) {
                            Group {
                                if let snapshot {
                                    Image(decorative: snapshot, scale: 1)
                                        .resizable()
                                        .scaledToFit()
                                        .frame(maxWidth: 360, maxHeight: 260)
                                        .clipShape(RoundedRectangle(cornerRadius: 8))
                                } else {
                                    RoundedRectangle(cornerRadius: 8)
                                        .fill(.quaternary.opacity(0.32))
                                        .frame(width: 320, height: 220)
                                        .overlay(Text(locale.ui("还没有抓拍"))
                                            .consoleFont(12)
                                            .foregroundStyle(.secondary)
                                            .padding(8))
                                }
                            }
                            VStack(alignment: .leading, spacing: 8) {
                                Button(locale.ui(capturing ? "正在抓拍" : "抓一张")) { capturing = true }
                                    .disabled(capturing || model.client == nil)
                                if let snapshotError {
                                    Text(snapshotError).consoleFont(12).foregroundStyle(.orange)
                                }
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
        .task(id: capturing) {
            if capturing { await capture() }
        }
    }

    private func capture() async {
        guard let client = model.client else {
            capturing = false
            return
        }
        defer { capturing = false }
        snapshotError = nil
        do {
            let reply = try await client.post("/api/vision/snapshot", as: SnapshotReply.self)
            guard model.isCurrent(client), !Task.isCancelled else { return }
            let image = await Self.decodeSnapshot(reply.jpeg)
            guard model.isCurrent(client), !Task.isCancelled else { return }
            if let image {
                snapshot = image
            } else {
                snapshotError = locale.ui("画面解码失败")
            }
        } catch {
            guard model.isCurrent(client), !Task.isCancelled else { return }
            snapshotError = locale.ui((error as? LocalizedError)?.errorDescription ?? "抓拍失败")
        }
    }

    private nonisolated struct SnapshotReply: Decodable {
        let jpeg: String
    }

    @concurrent
    nonisolated private static func decodeSnapshot(_ jpeg: String) async -> CGImage? {
        guard let data = Data(base64Encoded: jpeg),
              let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        return CGImageSourceCreateImageAtIndex(source, 0,
            [kCGImageSourceShouldCacheImmediately: true] as CFDictionary)
    }
}
