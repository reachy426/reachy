import AppKit
import SwiftUI

nonisolated enum HanTypeface: String, Codable {
    case system, hiragino, song

    var postScriptName: String? {
        switch self {
        case .system: nil
        case .hiragino: "HiraginoSansGB-W3"
        case .song: "STSong"
        }
    }
}

nonisolated enum LatinTypeface: String, Codable {
    case system, avenir, georgia, menlo

    var postScriptName: String? {
        switch self {
        case .system: nil
        case .avenir: "AvenirNext-Regular"
        case .georgia: "Georgia"
        case .menlo: "Menlo-Regular"
        }
    }
}

struct DialogueTypeface: View {
    enum Speaker { case user, robot, musicTitle, musicLyric }

    let text: String
    let speaker: Speaker
    let ink: CaptionInk
    @Environment(\.stageAppearance) private var appearance
    @Environment(\.captionProgress) private var captionProgress
    @Environment(\.captionNeedsGlyphs) private var needsGlyphs
    @ScaledMetric private var scale: CGFloat

    init(text: String, speaker: Speaker, ink: CaptionInk = .original) {
        self.text = text
        self.speaker = speaker
        self.ink = ink
        _scale = ScaledMetric(wrappedValue: 1, relativeTo: speaker == .robot || speaker == .musicLyric ? .title : .body)
    }

    private var style: (fonts: DialogueFonts, size: Double) {
        switch speaker {
        case .user: (appearance.transcriptTypefaces, appearance.transcriptSize)
        case .robot: (appearance.replyTypefaces, appearance.replySize)
        case .musicTitle: (appearance.musicTitle.fonts, appearance.musicTitle.size)
        case .musicLyric: (appearance.musicLyric.fonts, appearance.musicLyric.size)
        }
    }

    private var size: CGFloat { scale * style.size }

    @ViewBuilder var body: some View {
        let typefaces = style.fonts
        let han = font(typefaces.han)
        let latin = font(typefaces.latin)
        let face = Group {
            if han == nil && latin == nil {
                Text(text)
            } else {
                Text(styled(han: han, latin: latin))
            }
        }
        .font(.system(size: size, weight: speaker == .user ? .regular : .medium))
        if ink == .original && !needsGlyphs {
            face
        } else {
            // Native text still measures, selects, and exposes the full cue to VoiceOver.
            face.foregroundStyle(Color.clear).overlay {
                CaptionGlyphCanvas(text: text, fonts: typefaces, size: size, speaker: speaker,
                                   ink: ink, motion: captionProgress)
            }
        }
    }

    private func styled(han: Font?, latin: Font?) -> AttributedString {
        var result = AttributedString()
        for (segment, script) in Self.runs(text) {
            var part = AttributedString(segment)
            part.font = switch script {
            case .han: han
            case .latin: latin
            case .system: nil
            }
            result.append(part)
        }
        return result
    }

    private func font(_ name: String?) -> Font? {
        guard let name, NSFont(name: name, size: size) != nil else { return nil }
        return .custom(name, fixedSize: size)
    }

    nonisolated enum Script: Equatable { case han, latin, system }

    nonisolated static func runs(_ text: String) -> [(String, Script)] {
        var result: [(String, Script)] = []
        for character in text {
            let script: Script
            switch character.unicodeScalars.first?.value ?? 0 {
            case 0x3000...0x303F, 0x3400...0x4DBF, 0x4E00...0x9FFF, 0xF900...0xFAFF,
                0xFF01...0xFF60, 0x20000...0x2FA1F, 0x30000...0x323AF: script = .han
            case 0x20...0x7E, 0xC0...0x24F, 0x1E00...0x1EFF, 0x2010...0x2027: script = .latin
            default: script = .system
            }
            if result.last?.1 == script {
                result[result.count - 1].0.append(character)
            } else {
                result.append((String(character), script))
            }
        }
        return result
    }
}
