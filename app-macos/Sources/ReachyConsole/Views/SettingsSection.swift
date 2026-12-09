import SwiftUI

/// The requesting panel owns the draft; folding rows never drops pending edits.
struct SettingsSection: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    let groups: [String]
    @Binding var draft: [String: String?]
    var excluding: Set<String> = []

    var body: some View {
        let items = Self.visibleItems(model.settings?.items ?? [], draft: draft)
            .filter { !excluding.contains($0.env) }
        ForEach(groups, id: \.self) { group in
            let clusters = SettingsCluster.partition(items.filter { $0.group == group }, group: group)
            if !clusters.isEmpty {
                Card(title: locale.ui(groupTitle(group))) {
                    ForEach(clusters) { cluster in
                        if let title = cluster.title {
                            if cluster.folded {
                                DisclosureGroup(locale.ui(title)) { rows(cluster) }
                            } else {
                                SettingsSubgroup(title: locale.ui(title)) { rows(cluster) }
                            }
                        } else {
                            rows(cluster)
                        }
                    }
                }
            }
        }
    }

    nonisolated static func visibleItems(_ items: [SettingItem], draft: [String: String?]) -> [SettingItem] {
        let selector = items.first { $0.env == "QWEN_LIVE_PROVIDER" }
        let provider = (draft["QWEN_LIVE_PROVIDER"] ?? nil) ?? selector?.value.display
        guard provider == "qwen_platform" else { return items }
        return items.filter { $0.env != "QWEN_LIVE_REGION" && $0.env != "QWEN_LIVE_WORKSPACE_ID" }
    }

    private func rows(_ cluster: SettingsCluster) -> some View {
        VStack(spacing: 4) {
            ForEach(cluster.items) { item in
                SettingRow(item: item, draft: $draft)
                if item.env == "QWEN_LIVE_PROVIDER" {
                    Text(locale.ui("在「高级设置 → 密钥」保存所选平台的 API Key，再重启后端。"))
                        .font(.caption).foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }

    private func groupTitle(_ group: String) -> String {
        switch group {
        case "conn": "连接与设备"
        case "voice": "语音后端与细调"
        case "tts_provider": "TTS 引擎"
        case "stt": "拾音与识别"
        case "brain": "对话脑"
        case "vlm": "视觉模型（VLM）"
        case "vision": "相机与注视"
        case "music": "音乐与律动"
        case "drums": "鼓点引擎"
        case "presence": "情绪与存在感"
        default: group
        }
    }
}

nonisolated struct SettingsCluster: Identifiable {
    let title: String?
    let folded: Bool
    let items: [SettingItem]
    var id: String? { title }

    static func partition(_ items: [SettingItem], group: String) -> [Self] {
        var remaining = items
        var result: [Self] = []
        func take(_ title: String?, folded: Bool = false, prefixes: [String] = []) {
            func matches(_ item: SettingItem) -> Bool { prefixes.isEmpty || prefixes.contains(where: item.env.hasPrefix) }
            let selected = remaining.filter(matches)
            guard !selected.isEmpty else { return }
            result.append(Self(title: title, folded: folded, items: selected))
            remaining.removeAll(where: matches)
        }
        switch group {
        case "media":
            take("麦克风", prefixes: ["REACHY_MIC_"])
            take("扬声器", prefixes: ["REACHY_OUTPUT_"])
            take("摄像头", prefixes: ["REACHY_CAMERA_"])
            take(nil)
        case "conn":
            take("机器人连接", prefixes: ["REACHY_HOST", "REACHY_PORT"])
            take("媒体后端与索引", folded: true)
        case "voice":
            take("对话后端", prefixes: ["REACHY_VOICE_BACKEND"])
            take("千问 Live", folded: true, prefixes: ["QWEN_LIVE_", "DASHSCOPE_API_KEY"])
            take("声线与参数文件", folded: true, prefixes: ["REACHY_FX"])
            take("本地模型与音色", folded: true, prefixes: ["TTS_MODEL_", "TTS_VOICE_MODE", "TTS_SPEAKER", "TTS_REF_"])
            take("合成高级参数", folded: true)
        case "stt":
            take("语音识别", prefixes: ["STT_"])
            take("语音检测（VAD）", folded: true)
        case "music":
            take("播放与采集", prefixes: ["MUSIC_AUDIO_", "MUSIC_META_SOURCE", "MUSIC_SOUND_FLOOR", "MUSIC_IDLE_EXIT_SEC"])
            take("轮询与认证", folded: true, prefixes: ["METADATA_", "SPOTIFY_"])
            take("律动动作")
        case "brain":
            take("联网搜索", folded: true, prefixes: ["WEB_SEARCH_", "TAVILY_", "BRAVE_"])
            take("响应与记录", folded: true, prefixes: ["CLOUD_", "LOCAL_TEMPERATURE", "DIALOGUE_"])
            take("对话模型与路由")
        case "vision":
            take("相机与手势", prefixes: ["VISION_ENABLED", "VISION_FPS", "VISION_GESTURES_"])
            take("跟随细调", folded: true)
        case "presence":
            take("主动欢迎", prefixes: ["PROACTIVE_"])
            take("情绪与调度", folded: true)
        default:
            take(nil)
        }
        return result.filter { !$0.folded } + result.filter(\.folded)
    }
}
