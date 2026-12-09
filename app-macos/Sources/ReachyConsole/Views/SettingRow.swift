import SwiftUI

/// 设置行：按类型给开关 / 滑杆 / 选择器 / 文本框。
struct SettingRow: View {
    @Environment(\.locale) private var locale
    let item: SettingItem
    @Binding var draft: [String: String?]
    var devices: [MediaDevice]? = nil
    @Environment(AppModel.self) private var model
    @State private var volume: Double?

    private var label: String { locale.ui(item.label) }
    private var value: String { (draft[item.env] ?? nil) ?? item.value.display }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(label).consoleFont(14)
                HStack(spacing: 6) {
                    Text(item.env).font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary)
                    if item.restart != "hot" {
                        Text(restartLabel).consoleFont(12).foregroundStyle(ConsolePalette.muted)
                    }
                }
            }
            Spacer(minLength: 12)
            control.frame(maxWidth: 260, alignment: .trailing)
        }
        .padding(.vertical, 7)
    }

    private var restartLabel: String {
        switch item.restart {
        case "tts": locale.ui("重启 TTS")
        case "stt": locale.ui("重启 STT")
        case "llm": locale.ui("重启 LLM")
        case "vlm": locale.ui("重启 VLM")
        case "session": locale.ui("重开会话")
        default: locale.ui("下次启动")
        }
    }

    @ViewBuilder private var control: some View {
        if let devices {
            Picker(label, selection: Binding(get: { value }, set: { draft[item.env] = $0 })) {
                Text(locale.ui(item.env == "REACHY_CAMERA_DEVICE" ? "自动选择" : "系统默认")).tag("")
                if !value.isEmpty && !devices.contains(where: { $0.id == value }) {
                    Text("\(locale.ui("设备不可用")) · \(value)").tag(value)
                }
                ForEach(devices) { device in Text(device.name).tag(device.id) }
            }.labelsHidden()
        } else if item.env == "REACHY_OUTPUT_VOLUME" {
            HStack(spacing: 8) {
                let level = volume ?? Double(value) ?? 100
                Slider(value: Binding(get: { level }, set: { volume = $0 }).quantized(in: 0...100, step: 1),
                       in: 0...100) { Text(label) }.labelsHidden()
                Text("\(Int(level))%").monospacedDigit().frame(width: 48, alignment: .trailing)
            }
            .disabled(model.client == nil)
            .task(id: volume) {
                guard let volume else { return }
                do { try await Task.sleep(for: .milliseconds(200)) } catch { return }
                await model.applySettings([item.env: format(volume)], persist: true, restart: false)
                if !Task.isCancelled { self.volume = nil }
            }
        } else if item.secret {
            HStack(spacing: 6) {
                Image(systemName: model.secrets[item.env] == nil ? "lock.open" : "lock.fill")
                    .foregroundStyle(model.secrets[item.env] == nil ? Color.secondary : Color.teal)
                Text(model.secrets[item.env] == nil ? locale.ui("未设置（钥匙串）") : locale.ui("已存入钥匙串"))
                    .consoleFont(12)
            }
        } else if item.type == "bool" {
            Toggle(label, isOn: Binding(
                get: { value == "1" || value.lowercased() == "true" },
                set: { draft[item.env] = $0 ? "1" : "0" }
            )).labelsHidden()
        } else if let choices = item.choices {
            Picker(label, selection: Binding(
                get: { value },
                set: { draft[item.env] = $0 }
            )) {
                ForEach(choices, id: \.self) { choice in
                    Text(item.env == "TTS_BACKEND" ? ttsEngineTitle(choice, locale: locale) : choice).tag(choice)
                }
            }.labelsHidden()
        } else if item.type == "int" || item.type == "float" {
            HStack(spacing: 8) {
                if let range = item.sliderRange {
                    Slider(value: Binding(
                        get: { Double(value) ?? range.lowerBound },
                        set: { draft[item.env] = format($0) }
                    ).quantized(in: range, step: item.sliderStep), in: range) {
                        Text(label)
                    }.labelsHidden()
                }
                TextField(label, text: Binding(
                    get: { value },
                    set: { draft[item.env] = $0 }
                )).labelsHidden()
                .frame(width: 64)
                .textFieldStyle(.roundedBorder)
                .consoleFont(12).monospacedDigit()
            }
        } else {
            TextField(label, text: Binding(
                get: { value },
                set: { draft[item.env] = $0 }
            )).labelsHidden()
            .textFieldStyle(.roundedBorder)
            .consoleFont(13)
        }
    }

    private func format(_ value: Double) -> String {
        item.type == "int" ? String(Int(value.rounded())) : String(format: "%.10g", value)
    }
}

func ttsEngineTitle(_ engine: String, locale: Locale) -> String {
    switch engine {
    case "local": locale.ui("本地 Qwen3-TTS")
    case "drama-3": "Fish Audio Drama 3"
    case "s3-pro-free": "Fish Audio S3 Pro Free"
    case "seed-tts-3.0": "Seed TTS 3.0"
    default: engine
    }
}

/// 按分组渲染设置项；`draft` 由使用者持有以便统一 PATCH。
struct SettingsSection: View {
    @Environment(\.locale) private var locale
    let groups: [String]
    @Binding var draft: [String: String?]
    var excluding: Set<String> = []

    var body: some View {
        let items = (modelSettings ?? []).filter { groups.contains($0.group) && !excluding.contains($0.env) }
        ForEach(orderedGroups(items), id: \.self) { group in
            Card(title: groupTitle(group)) {
                VStack(spacing: 4) {
                    ForEach(items.filter { $0.group == group }) { item in
                        SettingRow(item: item, draft: $draft)
                    }
                }
            }
        }
    }

    @Environment(AppModel.self) private var model
    private var modelSettings: [SettingItem]? { model.settings?.items }

    private func orderedGroups(_ items: [SettingItem]) -> [String] {
        var seen: [String] = []
        for item in items where !seen.contains(item.group) { seen.append(item.group) }
        return seen
    }

    private func groupTitle(_ group: String) -> String {
        switch group {
        case "conn": locale.ui("连接与设备")
        case "voice": locale.ui("声线与 TTS")
        case "tts_provider": locale.ui("TTS 引擎")
        case "stt": locale.ui("识别与 VAD")
        case "brain": locale.ui("对话脑")
        case "vlm": locale.ui("视觉模型（VLM）")
        case "vision": locale.ui("相机与注视")
        case "music": locale.ui("音乐与律动")
        case "drums": locale.ui("鼓点引擎")
        case "presence": locale.ui("情绪与存在感")
        default: group
        }
    }
}
