import SwiftUI

struct CaptionMotionSettings: View {
    @Environment(\.locale) private var locale
    @Binding var motion: CaptionMotion
    let speaker: DialogueTypeface.Speaker
    let sample: String
    @State private var shown = true

    var body: some View {
        let entrances = CaptionEffect.standard + (speaker == .user ? [.voice, .random] : [])
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 12) {
                picker("入场", selection: $motion.enter, effects: entrances)
                picker("退场", selection: $motion.exit, effects: CaptionEffect.standard)
                Spacer(minLength: 0)
                Button(locale.ui(shown ? "预览退场" : "预览入场")) { shown.toggle() }
            }
            ZStack(alignment: .leading) {
                sampleText.hidden().accessibilityHidden(true)
                CaptionSlot(key: shown ? sample : nil, motion: motion, speaker: speaker) { sampleText }
            }
        }
    }

    private var sampleText: some View {
        DialogueTypeface(text: sample, speaker: speaker)
            .foregroundStyle(speaker == .robot ? ConsolePalette.ink : ConsolePalette.muted)
            .lineLimit(2)
    }

    private func picker(_ title: String, selection: Binding<CaptionEffect>, effects: [CaptionEffect]) -> some View {
        Picker(locale.ui(title), selection: selection) {
            ForEach(effects) { effect in Text(locale.ui(effect.title)).tag(effect) }
        }
        .pickerStyle(.menu)
    }
}
