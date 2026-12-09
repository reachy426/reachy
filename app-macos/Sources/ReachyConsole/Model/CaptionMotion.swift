import Foundation

nonisolated enum CaptionEffect: String, Codable, Identifiable {
    case original, none, fade, lift, wipe, voice, random

    static let standard: [Self] = [.original, .none, .fade, .lift, .wipe]
    var id: Self { self }

    var title: String {
        switch self {
        case .original: "默认"
        case .none: "无字效"
        case .fade: "淡变"
        case .lift: "轻推"
        case .wipe: "扫幕"
        case .voice: "随声音"
        case .random: "随机入场"
        }
    }

    func resolved(reduceMotion: Bool) -> Self {
        reduceMotion && self != .none ? .fade : self
    }
}

nonisolated struct CaptionMotion: Codable, Equatable {
    var enter: CaptionEffect = .original
    var exit: CaptionEffect = .original

    static let originalReply = Self(enter: .lift, exit: .fade)
    static let originalLyric = Self(enter: .none, exit: .none)

    static func transcript(legacy: String?) -> Self {
        switch legacy {
        case "off": Self(enter: .none, exit: .fade)
        case "random": Self(enter: .random, exit: .fade)
        default: Self(enter: .voice, exit: .fade)
        }
    }

    func resolved(against original: Self, reduceMotion: Bool) -> Self {
        Self(enter: (enter == .original ? original.enter : enter).resolved(reduceMotion: reduceMotion),
             exit: (exit == .original ? original.exit : exit).resolved(reduceMotion: reduceMotion))
    }
}
