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
                Card(title: locale.ui("舞台控件"), subtitle: locale.ui("移到右上角打开快捷开关，右下角打开设置。")) {
                    Picker(locale.ui("右上角快捷开关"), selection: $model.preferences.quickControl) {
                        ForEach(QuickStageControl.allCases) { option in Text(locale.ui(option.title)).tag(option) }
                    }
                    Toggle(locale.ui("自动隐藏舞台控件"), isOn: $model.preferences.hideControls).toggleStyle(.switch)
                }
                Card(title: locale.ui("我的转录")) {
                    Picker(locale.ui("中文字体"), selection: $model.preferences.hanTypeface) {
                        ForEach(HanTypeface.allCases) { face in Text(locale.ui(face.title)).tag(face) }
                    }
                    Picker(locale.ui("英文字体"), selection: $model.preferences.latinTypeface) {
                        ForEach(LatinTypeface.allCases) { face in Text(locale.ui(face.title)).tag(face) }
                    }
                    Picker(locale.ui("我的转录动画"), selection: $model.preferences.transcriptStyle) {
                        Text(locale.ui("随声音")).tag("voice")
                        Text(locale.ui("随机入场")).tag("random")
                        Text(locale.ui("关闭动画")).tag("off")
                    }
                    TranscriptTypeface(text: "你好，小瑞。 Hello, Reachy!")
                        .foregroundStyle(ConsolePalette.muted)
                }
                Card(title: locale.ui("颜色")) {
                    LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 14) {
                        swatch("玻璃颜色", $model.preferences.windowTint)
                        swatch("我的光晕", $model.preferences.listenTint)
                        swatch("小瑞的光晕", $model.preferences.speakTint)
                        swatch("转录底光", $model.preferences.transcriptTint)
                        swatch("图形强调色", $model.preferences.accentRGB)
                    }
                    preview
                }
                Card(title: locale.ui("舞台图形")) {
                    Picker(locale.ui("变化逻辑"), selection: $model.preferences.motion) {
                        Text(locale.ui("随声音")).tag(ConsolePreferences.MarkMotion.voice)
                        Text(locale.ui("自由呼吸")).tag(ConsolePreferences.MarkMotion.breathe)
                        Text(locale.ui("随机形变")).tag(ConsolePreferences.MarkMotion.drift)
                    }
                    .pickerStyle(.segmented)
                    HStack(spacing: 12) {
                        Slider(value: $model.preferences.speed.quantized(in: 0.25...2.5, step: 0.05), in: 0.25...2.5) {
                            Text(locale.ui("动画速度"))
                        }
                        Text(model.preferences.speed.formatted(.number.precision(.fractionLength(2)).locale(locale)) + "×")
                            .monospacedDigit()
                    }
                    Toggle(locale.ui("Glitch 撕裂效果"), isOn: $model.preferences.glitch).toggleStyle(.switch)
                    Toggle(locale.ui("Stripe 图形条纹"), isOn: $model.preferences.stripe).toggleStyle(.switch)
                    Toggle(locale.ui("CRT 舞台显像管"), isOn: $model.preferences.crt).toggleStyle(.switch)
                    Toggle(locale.ui("全屏 OLED 纯黑背景"), isOn: $model.preferences.oledBlack).toggleStyle(.switch)
                    ReachyMark(phase: .speaking, level: 0.6, startupAt: nil)
                        .frame(height: 108)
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
        case .ribbon: "柔带"
        case .ink: "墨环"
        case .orbit: "光轨"
        case .prism: "折面"
        case .lattice: "干涉格"
        case .spectrum: "频谱柱"
        case .telegraph: "电报码"
        case .needle: "机械表针"
        case .shutter: "六叶快门"
        case .helix: "双螺旋"
        case .arcTree: "电弧树"
        case .magnetic: "磁砂"
        case .shuttle: "导轨梭"
        case .bellows: "手风琴折页"
        case .parallax: "视差窗"
        case .starGate: "狭缝星门"
        case .terrain: "地形光台"
        case .docking: "对接信标"
        case .uplink: "火星上行"
        case .transfer: "转移轨道"
        case .tomogram: "断层扫描"
        case .synapse: "突触图"
        case .lunarRelay: "月面中继"
        case .registry: "身份条码"
        case .pixelFocus: "点阵焦点"
        case .celCockpit: "赛璐珞座舱"
        }
    }
}
