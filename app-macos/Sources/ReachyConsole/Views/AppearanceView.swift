import SwiftUI

struct AppearanceView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale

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
                GlassControls()
                Card(title: locale.ui("舞台控件"), subtitle: locale.ui("右上角打开设置。")) {
                    Toggle(locale.ui("自动隐藏舞台控件"), isOn: $model.preferences.hideControls).toggleStyle(.switch)
                    Picker(locale.ui("舞台屏幕效果"), selection: $model.preferences.displayMode) {
                        ForEach(StageDisplayMode.allCases) { mode in Text(locale.ui(mode.title)).tag(mode) }
                    }
                    .pickerStyle(.menu)
                    Toggle(locale.ui("全屏 OLED 纯黑背景"), isOn: $model.preferences.oledBlack).toggleStyle(.switch)
                    Text(locale.ui("仅在全屏对话舞台生效；关闭后使用静态玻璃色。"))
                        .font(.caption).foregroundStyle(.secondary)
                    Picker(locale.ui("未连接时的顶部文字"), selection: $model.preferences.offLabel) {
                        ForEach(OffStageLabel.allCases) { option in Text(locale.ui(option.title)).tag(option) }
                    }
                    if model.preferences.offLabel == .custom {
                        TextField(locale.ui("自定义顶部文字"), text: $model.preferences.offLabelText)
                    }
                }
                Card(title: locale.ui("我的转录")) {
                    InstalledFontPicker(title: "中文字体", selection: $model.preferences.transcriptTypefaces.han)
                    InstalledFontPicker(title: "英文字体", selection: $model.preferences.transcriptTypefaces.latin)
                    fontSize($model.preferences.transcriptSize)
                    Picker(locale.ui("我的转录动画"), selection: $model.preferences.transcriptStyle) {
                        Text(locale.ui("随声音")).tag("voice")
                        Text(locale.ui("随机入场")).tag("random")
                        Text(locale.ui("关闭动画")).tag("off")
                    }
                    DialogueTypeface(text: "你好，小瑞。 Hello, Reachy!", speaker: .user)
                        .foregroundStyle(ConsolePalette.muted)
                }
                Card(title: locale.ui("小瑞字幕")) {
                    InstalledFontPicker(title: "中文字体", selection: $model.preferences.replyTypefaces.han)
                    InstalledFontPicker(title: "英文字体", selection: $model.preferences.replyTypefaces.latin)
                    fontSize($model.preferences.replySize)
                    DialogueTypeface(text: "你好，我是小瑞。 Hello, I’m Reachy!", speaker: .robot)
                }
                Card(title: locale.ui("音乐文字")) {
                    musicText("显示歌名", style: $model.preferences.musicTitle)
                    Divider()
                    musicText("显示歌词", style: $model.preferences.musicLyric)
                }
                Card(title: locale.ui("颜色")) {
                    LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 14) {
                        swatch("玻璃颜色", $model.preferences.windowTint)
                        swatch("我的光晕", $model.preferences.listenTint)
                        swatch("小瑞的光晕", $model.preferences.speakTint)
                        swatch("转录底光", $model.preferences.transcriptTint)
                        swatch("图形强调色", $model.preferences.accentRGB)
                        swatch("Reachy Off", $model.preferences.offRGB)
                    }
                    TranscriptLamp(reduceMotion: true, start: nil).frame(height: 22)
                }
                GlyphAppearance()
                Button(locale.ui("恢复默认外观")) {
                    let language = model.preferences.language
                    model.preferences = ConsolePreferences(language: language)
                }
            }
            .padding(16)
        }
    }

    @ViewBuilder private func musicText(_ title: String, style: Binding<MusicTextStyle>) -> some View {
        Toggle(locale.ui(title), isOn: style.visible).toggleStyle(.switch)
        InstalledFontPicker(title: "中文字体", selection: style.fonts.han)
        InstalledFontPicker(title: "英文字体", selection: style.fonts.latin)
        fontSize(style.size)
    }

    private func fontSize(_ size: Binding<Double>) -> some View {
        let range = 8.0...40.0
        let value = size.wrappedValue.formatted(.number.precision(.fractionLength(0...1)).locale(locale)) + " pt"
        return HStack(spacing: 12) {
            Slider(value: size.quantized(in: range, step: 0.5), in: range) {
                Text(locale.ui("字号"))
            }
            .accessibilityValue(value)
            Text(value).monospacedDigit().accessibilityHidden(true)
        }
    }

    private func swatch(_ title: String, _ rgb: Binding<UInt32>) -> some View {
        ColorPicker(locale.ui(title), selection: Binding(get: { Color(hex: rgb.wrappedValue) },
                    set: { if let value = $0.consoleRGB { rgb.wrappedValue = value } }), supportsOpacity: false)
    }
}
