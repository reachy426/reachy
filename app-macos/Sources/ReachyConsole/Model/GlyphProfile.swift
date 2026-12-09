import Foundation

nonisolated struct GlyphProfile: Codable, Equatable {
    var mark = ConsolePreferences.Mark.fractured
    var motion = ConsolePreferences.MarkMotion.voice
    var speed = 1.0
    var glitch = false
    var stripe = false
    var halo = HaloStyle.fog
    var haloColorEffect: HaloColorEffect?

    var haloEffect: HaloColorEffect {
        get { haloColorEffect ?? .fixed }
        set { haloColorEffect = newValue == .fixed ? nil : newValue }
    }
}

nonisolated enum HaloColorEffect: String, Codable {
    case fixed, kick, flow
}

nonisolated enum OffStageLabel: String, Codable, CaseIterable, Identifiable {
    case notConnected, absent, custom, hidden

    var id: Self { self }
    var title: String {
        switch self {
        case .notConnected: "Reachy Not Connected"
        case .absent: "Reachy Absent"
        case .custom: "自定义"
        case .hidden: "隐藏"
        }
    }

    func text(custom: String) -> String? {
        switch self {
        case .notConnected, .absent: return title
        case .custom:
            let text = custom.trimmingCharacters(in: .whitespacesAndNewlines)
            return text.isEmpty ? nil : String(text.prefix(80))
        case .hidden: return nil
        }
    }
}
