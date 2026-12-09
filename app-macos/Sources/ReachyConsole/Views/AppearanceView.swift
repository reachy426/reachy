import SwiftUI

struct AppearanceView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale
    @State private var page = Page.stage

    private enum Page: String, CaseIterable, Identifiable {
        case stage = "舞台", dialogue = "对话字幕", music = "音乐文字", interface = "界面"
        var id: Self { self }
    }

    var body: some View {
        VStack(spacing: 0) {
            Picker(locale.ui("外观分类"), selection: $page) {
                ForEach(Page.allCases) { Text(locale.ui($0.rawValue)).tag($0) }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .padding(.horizontal, 16)
            ScrollView {
                VStack(alignment: .leading, spacing: 17) {
                    switch page {
                    case .stage: stage
                    case .dialogue: dialogue
                    case .music: music
                    case .interface: interface
                    }
                    if page == .dialogue || page == .music {
                        Button(locale.ui("恢复默认字效")) { model.preferences.restoreCaptionDefaults() }
                            .disabled(!hasCustomEffects)
                    }
                }
                .padding(16)
            }
            .id(page)
        }
    }

    private var hasCustomEffects: Bool {
        let prefs = model.preferences
        return prefs.captionLooks != .init() ||
            [prefs.transcriptCueMotion, prefs.replyCueMotion, prefs.lyricCueMotion].contains { $0 != .init() }
    }

    private var stage: some View {
        @Bindable var model = model
        return Group {
            GlyphAppearance()
            Card(title: locale.ui("舞台显示")) {
                Picker(locale.ui("舞台屏幕效果"), selection: $model.preferences.displayMode) {
                    Text(locale.ui(StageDisplayMode.none.title)).tag(StageDisplayMode.none)
                    ForEach(StageDisplayMode.Family.allCases) { family in
                        Section(locale.stageEffect(family.rawValue)) {
                            ForEach(family.modes) { mode in Text(locale.stageEffect(mode.title)).tag(mode) }
                        }
                    }
                }
                .pickerStyle(.menu)
                Toggle(locale.ui("全屏 OLED 纯黑背景"), isOn: $model.preferences.oledBlack).toggleStyle(.switch)
                    .help(locale.ui("仅在全屏对话舞台生效；关闭后使用静态玻璃色。"))
                Picker(locale.ui("未连接时的顶部文字"), selection: $model.preferences.offLabel) {
                    ForEach(OffStageLabel.allCases) { option in Text(locale.ui(option.title)).tag(option) }
                }
                if model.preferences.offLabel == .custom {
                    TextField(locale.ui("自定义顶部文字"), text: $model.preferences.offLabelText)
                }
            }
            Card(title: locale.ui("颜色")) {
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 14) {
                    swatch("我的光晕", $model.preferences.listenTint)
                    swatch("小瑞的光晕", $model.preferences.speakTint)
                    swatch("转录底光", $model.preferences.transcriptTint)
                    swatch("图形强调色", $model.preferences.accentRGB)
                    swatch("Reachy Off", $model.preferences.offRGB)
                }
                TranscriptLamp(reduceMotion: true, start: nil).frame(height: 22)
            }
        }
    }

    private var dialogue: some View {
        @Bindable var model = model
        return Group {
            Card(title: locale.ui("我的转录")) {
                fontControls($model.preferences.transcriptTypefaces, size: $model.preferences.transcriptSize)
                CaptionMotionSettings(motion: $model.preferences.transcriptCueMotion,
                                      look: $model.preferences.captionLooks.transcript, speaker: .user,
                                      sample: "你好，小瑞。 Hello, Reachy!")
            }
            Card(title: locale.ui("小瑞字幕")) {
                fontControls($model.preferences.replyTypefaces, size: $model.preferences.replySize)
                CaptionMotionSettings(motion: $model.preferences.replyCueMotion,
                                      look: $model.preferences.captionLooks.reply, speaker: .robot,
                                      sample: "你好，我是小瑞。 Hello, I’m Reachy!")
            }
        }
    }

    private var music: some View {
        @Bindable var model = model
        return Group {
            Card(title: locale.ui("歌名")) {
                musicText("显示歌名", style: $model.preferences.musicTitle)
            }
            Card(title: locale.ui("歌词")) {
                musicText("显示歌词", style: $model.preferences.musicLyric)
                CaptionMotionSettings(motion: $model.preferences.lyricCueMotion,
                                      look: $model.preferences.captionLooks.lyric, speaker: .musicLyric,
                                      sample: "晚风吹过 · The evening wind")
            }
        }
    }

    private var interface: some View {
        @Bindable var model = model
        return Group {
            Card(title: locale.ui("界面与控件")) {
                Picker(locale.ui("界面语言"), selection: $model.preferences.language) {
                    Text(locale.ui("跟随系统")).tag(ConsolePreferences.Language.system)
                    Text(verbatim: "简体中文").tag(ConsolePreferences.Language.zh)
                    Text(verbatim: "English").tag(ConsolePreferences.Language.en)
                }
                .pickerStyle(.segmented)
                Toggle(locale.ui("自动隐藏舞台控件"), isOn: $model.preferences.hideControls).toggleStyle(.switch)
                    .help(locale.ui("右上角打开设置。"))
            }
            GlassControls()
            swatch("玻璃颜色", $model.preferences.windowTint)
            Button(locale.ui("恢复默认外观")) {
                let language = model.preferences.language
                model.preferences = ConsolePreferences(language: language)
            }
        }
    }

    @ViewBuilder private func musicText(_ title: String, style: Binding<MusicTextStyle>) -> some View {
        Toggle(locale.ui(title), isOn: style.visible).toggleStyle(.switch)
        fontControls(style.fonts, size: style.size)
    }

    private func fontControls(_ fonts: Binding<DialogueFonts>, size: Binding<Double>) -> some View {
        VStack(spacing: 8) {
            InstalledFontPicker(title: "中文字体", selection: fonts.han)
            InstalledFontPicker(title: "英文字体", selection: fonts.latin)
            fontSize(size)
        }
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
