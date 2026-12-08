import SwiftUI

struct AppearanceView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    var body: some View {
        @Bindable var model = model
        ScrollView {
            VStack(alignment: .leading, spacing: 17) {
                Card(title: locale.ui("语言")) {
                    Picker(locale.ui("界面语言"), selection: $model.preferences.language) {
                        Text(locale.ui("跟随系统")).tag(ConsolePreferences.Language.system)
                        Text(verbatim: "简体中文").tag(ConsolePreferences.Language.zh)
                        Text(verbatim: "English").tag(ConsolePreferences.Language.en)
                    }
                    .pickerStyle(.segmented)
                }
                Card(title: locale.ui("液态玻璃"), subtitle: locale.ui("模糊为原生材质分档，透明度控制烟灰底色。")) {
                    Picker(locale.ui("模糊程度"), selection: $model.preferences.glass) {
                        Text(locale.ui("清透")).tag(ConsolePreferences.Glass.clear)
                        Text(locale.ui("标准")).tag(ConsolePreferences.Glass.standard)
                        Text(locale.ui("磨砂")).tag(ConsolePreferences.Glass.frosted)
                    }
                    .pickerStyle(.segmented)
                    Slider(value: $model.preferences.transparency, in: 0...0.78, step: 0.01) {
                        Text(locale.ui("透明度"))
                    }
                    .accessibilityValue(model.preferences.transparency.formatted(.percent.locale(locale)))
                    if reduceTransparency {
                        Text(locale.ui("macOS 已启用减少透明度，暂用实色。"))
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                Card(title: locale.ui("颜色")) {
                    LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 14) {
                        swatch("窗体色调", $model.preferences.windowTint)
                        swatch("我的光晕", $model.preferences.listenTint)
                        swatch("小瑞的光晕", $model.preferences.speakTint)
                        swatch("转录底光", $model.preferences.transcriptTint)
                    }
                    preview
                }
                Card(title: locale.ui("舞台图形"), subtitle: locale.ui("内置矢量预设，跟随说话音量。")) {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 106), spacing: 8)], spacing: 8) {
                        ForEach(ConsolePreferences.Mark.allCases) { preset in
                            let selected = model.preferences.mark == preset
                            Button { model.preferences.mark = preset } label: {
                                VStack(spacing: 8) {
                                    StageGlyph(preset: preset, radius: 20).frame(width: 48, height: 48)
                                        .accessibilityHidden(true)
                                    Text(locale.ui(preset.title)).font(.caption)
                                }
                                .frame(maxWidth: .infinity, minHeight: 78)
                                .contentShape(RoundedRectangle(cornerRadius: 18))
                                .selectionBubble(selected)
                            }
                            .buttonStyle(.plain)
                            .accessibilityAddTraits(selected ? .isSelected : [])
                        }
                    }
                }
                Button(locale.ui("恢复默认外观")) {
                    let language = model.preferences.language
                    model.preferences = ConsolePreferences(language: language)
                }
            }
            .padding(16)
        }
    }

    private var preview: some View {
        HStack(spacing: 16) {
            previewMark(locale.ui("倾听"), tint: model.preferences.listenTint, warm: false)
            previewMark(locale.ui("播报"), tint: model.preferences.speakTint, warm: true)
        }
        .padding(.bottom, 8)
        .background(alignment: .bottom) {
            TranscriptLamp(reduceMotion: true, start: nil).frame(height: 30)
        }
    }

    private func previewMark(_ title: String, tint: UInt32, warm: Bool) -> some View {
        VStack(spacing: 4) {
            ZStack {
                HaloLight(frame: HaloMotion.preview.frame(at: 0), radius: 22, warm: warm, tintRGB: tint)
                    .frame(width: 118, height: 72)
                StageGlyph(preset: model.preferences.mark, radius: 19).frame(width: 48, height: 48)
            }
            .accessibilityHidden(true)
            Text(title).font(.caption).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity)
    }

    private func swatch(_ title: String, _ rgb: Binding<UInt32>) -> some View {
        ColorPicker(locale.ui(title), selection: Binding(get: { Color(hex: rgb.wrappedValue) },
                    set: { if let value = $0.consoleRGB { rgb.wrappedValue = value } }), supportsOpacity: false)
    }
}

extension ConsolePreferences.Mark {
    var title: String {
        switch self {
        case .fractured: "撕裂环"
        case .circle: "极简圆"
        case .echo: "双环回声"
        case .wave: "水平声线"
        case .dots: "双点脉冲"
        }
    }
}
