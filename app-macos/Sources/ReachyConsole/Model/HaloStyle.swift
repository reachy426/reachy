nonisolated enum HaloStyle: String, Codable, CaseIterable, Identifiable {
    case fog, classic, game, vector, aurora, caustics, dust, leak, contours, random
    case reachyOff = "reachy-off"

    var id: Self { self }

    static let normal = allCases.filter { $0 != .reachyOff }
    static let fixed = normal.filter { $0 != .random }

    var title: String {
        switch self {
        case .fog: "烟雾"
        case .classic: "经典光晕"
        case .game: "游戏特效"
        case .vector: "自制矢量"
        case .aurora: "极光薄纱"
        case .caustics: "水波焦散"
        case .dust: "浮游星尘"
        case .leak: "镜头漏光"
        case .contours: "地形光纹"
        case .random: "随机光晕"
        case .reachyOff: "Reachy Off"
        }
    }

    var textures: [String] {
        switch self {
        case .fog: ["fog", "fog-lobes", "fog-plume"]
        case .game: ["game-vortex", "game-cut", "game-magic"]
        case .vector: ["vector-shards", "vector-arcs"]
        case .random, .reachyOff: []
        default: [rawValue]
        }
    }
}

nonisolated struct HaloChoice: Equatable {
    let style: HaloStyle
    let texture: String

    static func preview(_ style: HaloStyle, warm: Bool = false) -> Self {
        let fixed = style == .random ? (warm ? HaloStyle.aurora : .game) : style
        let textures = fixed.textures
        return Self(style: fixed, texture: (warm ? textures.last : textures.first) ?? "")
    }

    static func next(for setting: HaloStyle, after previous: Self?) -> Self {
        let style = setting == .random ? HaloStyle.fixed.filter { $0 != previous?.style }.randomElement() ?? .fog : setting
        let textures = style.textures
        let alternatives = textures.filter { $0 != previous?.texture }
        return Self(style: style, texture: (alternatives.isEmpty ? textures : alternatives).randomElement() ?? "")
    }
}
