import SwiftUI

struct CaptionArtwork: View {
    @Environment(\.captionProgress) private var progress
    let text: String
    let speaker: DialogueTypeface.Speaker
    let look: CaptionLook

    @ViewBuilder var body: some View {
        let face = DialogueTypeface(text: text, speaker: speaker, ink: look.ink)
            .foregroundStyle(speaker == .robot ? ConsolePalette.ink : ConsolePalette.muted)
            .modifier(CaptionTextEffects(motion: progress))
        if look.border == .none {
            face
        } else {
            face.padding(.horizontal, 9).padding(.vertical, 5)
                .background {
                    CaptionFrame(kind: look.border, drawn: progress.frame).opacity(progress.frameOpacity)
                }
        }
    }
}
