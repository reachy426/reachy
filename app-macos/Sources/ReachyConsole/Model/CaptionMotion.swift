import Foundation

nonisolated enum CaptionEffect: String, Codable, Identifiable {
    case original, none, fade, lift, wipe, voice, random
    case slide, slideSide, wipeUp, wipeCenter, zoom, pop, slam, focus, flip, foreground
    case stagger, typewriter, tracking, outline, assemble, glitch, dissolve

    enum Family: String, CaseIterable, Identifiable {
        case cut = "剪辑", camera = "镜头", typography = "排字", texture = "特效"
        var id: Self { self }

        var effects: [CaptionEffect] {
            switch self {
            case .cut: [.original, .none, .fade, .lift]
            case .camera: [.slide, .slideSide, .wipe, .wipeUp, .wipeCenter, .zoom, .pop, .slam, .focus, .flip, .foreground]
            case .typography: [.stagger, .typewriter, .tracking, .outline]
            case .texture: [.assemble, .glitch, .dissolve]
            }
        }
    }

    var needsGlyphs: Bool {
        switch self {
        case .stagger, .typewriter, .tracking, .outline, .assemble, .glitch, .dissolve: true
        default: false
        }
    }

    var duration: Double {
        switch self {
        case .none: 0
        case .fade, .lift: 0.16
        case .outline, .assemble, .dissolve, .foreground: 0.24
        default: 0.21
        }
    }
    var id: Self { self }

    var title: String {
        switch self {
        case .original: "默认"
        case .none: "直切"
        case .fade: "淡变"
        case .lift: "轻推"
        case .wipe: "横向扫幕"
        case .voice: "随声音"
        case .random: "随机入场"
        case .slide: "上下滑动"
        case .slideSide: "侧向滑动"
        case .wipeUp: "纵向扫幕"
        case .wipeCenter: "中央开合"
        case .zoom: "缩放"
        case .pop: "弹入与缩退"
        case .slam: "撞入与甩退"
        case .focus: "对焦与失焦"
        case .flip: "透视翻转"
        case .foreground: "前景遮挡"
        case .stagger: "逐字错峰"
        case .typewriter: "打字机"
        case .tracking: "字距开合"
        case .outline: "勾勒与填实"
        case .assemble: "碎片拼装"
        case .glitch: "故障错位"
        case .dissolve: "粒子消散"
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
