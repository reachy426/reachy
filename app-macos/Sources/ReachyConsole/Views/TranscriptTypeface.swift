import AppKit
import SwiftUI

nonisolated enum HanTypeface: String, Codable, CaseIterable, Identifiable {
    case system, hiragino, song
    var id: Self { self }
    var title: String {
        switch self {
        case .system: "跟随系统"
        case .hiragino: "冬青黑体"
        case .song: "华文宋体"
        }
    }
    var postScriptName: String? {
        switch self {
        case .system: nil
        case .hiragino: "HiraginoSansGB-W3"
        case .song: "STSong"
        }
    }
}

nonisolated enum LatinTypeface: String, Codable, CaseIterable, Identifiable {
    case system, avenir, georgia, menlo
    var id: Self { self }
    var title: String {
        switch self {
        case .system: "跟随系统"
        case .avenir: "Avenir Next"
        case .georgia: "Georgia"
        case .menlo: "Menlo"
        }
    }
    var postScriptName: String? {
        switch self {
        case .system: nil
        case .avenir: "AvenirNext-Regular"
        case .georgia: "Georgia"
        case .menlo: "Menlo-Regular"
        }
    }
}

struct TranscriptTypeface: View {
    let text: String
    @Environment(\.stageAppearance) private var appearance
    @ScaledMetric(relativeTo: .caption2) private var size = 10.5

    var body: some View {
        if appearance.hanTypeface == .system && appearance.latinTypeface == .system {
            Text(text).consoleFont(10.5)
        } else {
            Text(styled(text))
        }
    }

    private func styled(_ text: String) -> AttributedString {
        let han = font(appearance.hanTypeface.postScriptName)
        let latin = font(appearance.latinTypeface.postScriptName)
        var result = AttributedString()
        for (segment, script) in Self.runs(text) {
            var part = AttributedString(segment)
            part.font = switch script {
            case .han: han
            case .latin: latin
            case .system: .system(size: size)
            }
            result.append(part)
        }
        return result
    }

    private func font(_ name: String?) -> Font {
        guard let name, NSFont(name: name, size: size) != nil else { return .system(size: size) }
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
