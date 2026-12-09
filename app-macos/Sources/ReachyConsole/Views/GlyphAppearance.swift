import SwiftUI

struct GlyphAppearance: View {
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var editingOff: Bool?
    @State private var category = ConsolePreferences.Mark.Category.geometry
    @State private var previewStarted: Date?

    private var reachyOff: Bool { editingOff ?? !model.connected }

    var body: some View {
        @Bindable var model = model
        let profile = reachyOff ? $model.preferences.offGlyph : $model.preferences.onGlyph
        Card(title: locale.ui("舞台图形"), subtitle: locale.ui("舞台按机器人连接状态自动切换。")) {
            Picker(locale.ui("编辑外观"), selection: Binding(get: { reachyOff }, set: { editingOff = $0 })) {
                Text(verbatim: "Reachy On").tag(false)
                Text(verbatim: "Reachy Off").tag(true)
            }
            .pickerStyle(.segmented)
            haloControls(profile, offColor: reachyOff ? $model.preferences.offHaloRGB : nil)
            motionControls(profile)
            glyphPicker(profile)
        }
        .onChange(of: profile.mark.wrappedValue, initial: true) { _, mark in category = mark.category }
        .onChange(of: reachyOff) { _, _ in category = profile.mark.wrappedValue.category }
        .onDisappear { editingOff = nil }
    }

    private func haloControls(_ profile: Binding<GlyphProfile>, offColor: Binding<UInt32>?) -> some View {
        SettingsSubgroup(title: locale.ui("光晕")) {
            Picker(locale.ui("光晕样式"), selection: profile.halo) {
                ForEach(HaloStyle.Category.allCases) { category in
                    Section(locale.ui(category.rawValue)) {
                        ForEach(HaloStyle.allCases.filter { $0.category == category && (reachyOff || $0 != .reachyOff) }) { style in
                            Text(locale.ui(style.title)).tag(style)
                        }
                    }
                }
            }
            .pickerStyle(.menu)
            HaloColorSettings(color: offColor, effect: profile.haloEffect)
            if profile.halo.wrappedValue == .random {
                Text(locale.ui("开始倾听或播报时换样式，预览为示例。"))
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private func motionControls(_ profile: Binding<GlyphProfile>) -> some View {
        SettingsSubgroup(title: locale.ui("图形动画与特效")) {
            if profile.mark.wrappedValue.usesSharedPose {
                Picker(locale.ui("变化逻辑"), selection: profile.motion) {
                    Text(locale.ui("随声音")).tag(ConsolePreferences.MarkMotion.voice)
                    Text(locale.ui("自由呼吸")).tag(ConsolePreferences.MarkMotion.breathe)
                    Text(locale.ui("随机形变")).tag(ConsolePreferences.MarkMotion.drift)
                }
                .pickerStyle(.segmented)
            } else {
                LabeledContent(locale.ui("变化逻辑"), value: locale.ui("图形专属"))
            }
            HStack(spacing: 12) {
                Slider(value: profile.speed.quantized(in: 0.25...2.5, step: 0.05), in: 0.25...2.5) {
                    Text(locale.ui("动画速度"))
                }
                Text(profile.speed.wrappedValue.formatted(.number.precision(.fractionLength(2)).locale(locale)) + "×")
                    .monospacedDigit()
            }
            Toggle(locale.ui("Glitch 撕裂效果"), isOn: profile.glitch).toggleStyle(.switch)
            Toggle(locale.ui("Stripe 图形条纹"), isOn: profile.stripe).toggleStyle(.switch)
        }
    }

    private func glyphPicker(_ profile: Binding<GlyphProfile>) -> some View {
        SettingsSubgroup(title: locale.ui("图形与预览")) {
            preview
            Button(locale.ui("重播图形开场")) { previewStarted = .now }
                .disabled(reduceMotion)
            Picker(locale.ui("图形分类"), selection: $category) {
                ForEach(ConsolePreferences.Mark.Category.allCases) { group in
                    Text(locale.ui(group.title)).tag(group)
                }
            }
            .pickerStyle(.menu)
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 106), spacing: 8)], spacing: 8) {
                ForEach(category.marks) { preset in
                    let selected = profile.mark.wrappedValue == preset
                    Button { profile.mark.wrappedValue = preset } label: {
                        VStack(spacing: 8) {
                            StageGlyph(preset: preset, radius: 20, reachyOff: reachyOff)
                                .frame(width: 48, height: 48).accessibilityHidden(true)
                            Text(locale.ui(preset.title)).font(.caption)
                                .lineLimit(2).multilineTextAlignment(.center)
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
    }

    private var preview: some View {
        ZStack {
            Group {
                if !reduceMotion && model.preferences.glyph(reachyOff: reachyOff).haloEffect == .kick {
                    TimelineView(.periodic(from: .now, by: 0.8)) { context in
                        haloPreview(kick: Int(context.date.timeIntervalSinceReferenceDate / 0.8))
                    }
                } else {
                    haloPreview(kick: nil)
                }
            }.frame(width: 158, height: 158)
            ReachyMark(phase: .speaking, level: 0.6, startupAt: previewStarted, reachyOff: reachyOff)
                .frame(maxWidth: 440).frame(height: 108)
                .id(previewStarted)
        }
        .frame(maxWidth: .infinity)
        .frame(height: 158)
        .modifier(StageDisplayOptics(mode: model.preferences.displayMode, preview: true))
        .clipped()
        .accessibilityHidden(true)
    }

    private func haloPreview(kick: Int?) -> some View {
        VoiceHalo(phase: .speaking, level: 0.6, radius: 27, reachyOff: reachyOff, musicPlaying: true, kickIndex: kick)
    }
}
