import SwiftUI

struct CaptionMotionSettings: View {
    @Environment(\.locale) private var locale
    @Binding var motion: CaptionMotion
    @Binding var look: CaptionLook
    let speaker: DialogueTypeface.Speaker
    let sample: String
    @State private var shown = true

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 12) {
                Picker(locale.caption("字形"), selection: $look.ink) {
                    ForEach(CaptionInk.allCases) { Text(locale.caption($0.title)).tag($0) }
                }
                Picker(locale.caption("行框"), selection: $look.border) {
                    ForEach(CaptionBorder.allCases) { Text(locale.caption($0.title)).tag($0) }
                }
                if look.border != .none {
                    Toggle(locale.caption("绘制边框"), isOn: $look.drawBorder).toggleStyle(.checkbox)
                        .help(locale.caption("入场先描边框，退场时收线；直切不拖延文字。"))
                }
            }
            .pickerStyle(.menu)
            HStack(spacing: 12) {
                picker("入场", selection: $motion.enter, voiceChoices: speaker == .user)
                picker("退场", selection: $motion.exit, voiceChoices: false)
                Spacer(minLength: 0)
                Button(locale.ui(shown ? "预览退场" : "预览入场")) { shown.toggle() }
            }
            ZStack(alignment: .leading) {
                sampleText.hidden().accessibilityHidden(true)
                CaptionSlot(cue: shown ? CaptionCue(text: sample, speaker: speaker, motion: motion, look: look) : nil) { cue in
                    CaptionArtwork(text: cue.text, speaker: cue.speaker, look: cue.look).lineLimit(2)
                }
            }
        }
    }

    private var sampleText: some View {
        CaptionArtwork(text: sample, speaker: speaker, look: look).lineLimit(2)
    }

    private func picker(_ title: String, selection: Binding<CaptionEffect>, voiceChoices: Bool) -> some View {
        Picker(locale.ui(title), selection: selection) {
            ForEach(CaptionEffect.Family.allCases) { family in
                Section(locale.caption(family.rawValue)) {
                    ForEach(family.effects) { Text(locale.caption($0.title)).tag($0) }
                    if family == .cut && voiceChoices {
                        Text(locale.ui("随声音")).tag(CaptionEffect.voice)
                        Text(locale.ui("随机入场")).tag(CaptionEffect.random)
                    }
                }
            }
        }
        .pickerStyle(.menu)
    }
}
