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
                    Text(choiceTitle(choice)).tag(choice)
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

    private func choiceTitle(_ choice: String) -> String {
        switch (item.env, choice) {
        case ("TTS_BACKEND", _): ttsEngineTitle(choice, locale: locale)
        case ("QWEN_LIVE_PROVIDER", "qwen_platform"): locale.ui("千问 AI 平台")
        case ("QWEN_LIVE_PROVIDER", "bailian"): locale.ui("阿里云百炼")
        default: choice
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
