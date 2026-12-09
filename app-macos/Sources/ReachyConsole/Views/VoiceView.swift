import SwiftUI

struct VoiceView: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    @State private var draft: [String: String?] = [:]
    @State private var fxParams: [String: Double] = [:]
    @State private var editingFXParams = false
    @State private var applyingFX = false
    @State private var sayText = ""

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    SettingsSection(groups: ["tts_provider"], draft: $draft)
                    if model.session.llmEngine == "qwen_live" {
                        Text(locale.ui("千问 Live 不使用本地 TTS 或声线特效。"))
                            .font(.caption).foregroundStyle(.secondary)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        sayCard
                        fxCard
                    }
                    transcriptCard
                    SettingsSection(groups: ["voice", "stt"], draft: $draft, excluding: ["TTS_SPEAKER"])
                }
                .padding(16)
            }
            SettingsApplyBar(draft: $draft)
        }
        .onChange(of: model.session.fxParams) { _, new in
            if !editingFXParams && !applyingFX { fxParams = new }
        }
        .onAppear { fxParams = model.session.fxParams }
    }

    private var fxCard: some View {
        Card(title: locale.ui("声线预设"), subtitle: locale.ui("热切换，无需重启会话；参数改动写回 fx_params.json")) {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 132), spacing: 8)],
                      alignment: .leading, spacing: 8) {
                ForEach((model.library?.fx.keys.sorted() ?? []), id: \.self) { name in
                    Button {
                        Task { await applyFX { await model.setFX(name) } }
                    } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(name).consoleFont(14, medium: true)
                            Text(model.session.fx == name ? locale.ui("当前") : locale.ui("选择声线"))
                                .consoleFont(12).foregroundStyle(.secondary)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(10)
                        .contentShape(Capsule())
                        .selectionBubble(model.session.fx == name)
                    }
                    .buttonStyle(.plain)
                    .disabled(editingFXParams || applyingFX)
                    .accessibilityAddTraits(model.session.fx == name ? .isSelected : [])
                }
            }
            if !fxParams.isEmpty {
                VStack(spacing: 2) {
                    ForEach(fxParams.keys.sorted(), id: \.self) { key in
                        HStack {
                            Text(key).consoleFont(12)
                            Spacer()
                            let limits = range(for: key)
                            Slider(value: Binding(
                                get: { fxParams[key] ?? 0 },
                                set: { fxParams[key] = $0 }
                            ).quantized(in: limits, step: 0.01), in: limits, onEditingChanged: { editing in
                                editingFXParams = editing
                                if !editing {
                                    let values = fxParams
                                    Task { await applyFX { await model.setFXParams(values) } }
                                }
                            })
                            .disabled(applyingFX)
                            .frame(width: 170)
                            Text(String(format: "%.2f", fxParams[key] ?? 0))
                                .consoleFont(12).monospacedDigit().frame(width: 44, alignment: .trailing)
                        }
                    }
                }
                .padding(.top, 8)
            }
        }
    }

    private func applyFX(_ operation: () async -> Void) async {
        guard !applyingFX else { return }
        applyingFX = true
        defer { applyingFX = false }
        await operation()
        fxParams = model.session.fxParams
    }

    private var sayCard: some View {
        Card(title: locale.ui("试听"), subtitle: locale.ui("直接走 TTS 与声线 FX，不经过对话脑")) {
            if let engine = model.session.ttsEngine {
                LabeledContent(locale.ui("当前 TTS 引擎"), value: ttsEngineTitle(engine, locale: locale))
                    .font(.caption).foregroundStyle(.secondary)
            }
            if model.session.ttsEngine == nil || model.session.ttsEngine == "local",
               let speaker = model.settings?.items.first(where: { $0.env == "TTS_SPEAKER" }) {
                SettingRow(item: speaker, draft: $draft)
            }
            HStack(spacing: 8) {
                TextField(locale.ui("要说的话"), text: $sayText).textFieldStyle(.roundedBorder)
                Button(locale.ui("说一句")) { Task { await model.say(sayText.nonEmpty ?? locale.ui("你好，我是小瑞。")) } }
                    .disabled(!model.session.ttsReady || sayText.isEmpty)
                if !model.session.ttsReady {
                    Text(locale.ui("需要先开始互动")).consoleFont(12).foregroundStyle(.secondary)
                }
            }
        }
    }

    private var transcriptCard: some View {
        Card(title: locale.ui("实时转写与回复")) {
            if model.transcript.isEmpty {
                Text(locale.ui("还没有转写内容。")).consoleFont(14).foregroundStyle(.secondary)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(Array(model.transcript.suffix(40).enumerated()), id: \.offset) { _, row in
                            TranscriptLine(role: row.role, text: row.text)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 260)
            }
        }
    }

    private func range(for key: String) -> ClosedRange<Double> {
        switch key {
        case "ring_freq", "bp_low", "bp_high": 0...2000
        case "ring_depth", "vibrato_depth", "mix", "comb_feedback": 0...1
        case "comb_ms": 0...20
        case "vibrato_rate": 0...12
        case "crush_step": 1...8
        case "drive": 1...3
        default: 0...1
        }
    }
}
