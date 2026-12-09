nonisolated enum HaloStyle: String, Codable, CaseIterable, Identifiable {
    case fog, classic
    case gameVortex = "game" // Keep the saved value of the original Game EFX picker.
    case gameCut = "game-cut"
    case gameMagic = "game-magic"
    case vector, aurora, caustics, dust, leak, contours
    case inkBloom, magma, mercury, foam, wavefront, counterflow
    case satellites, comet, meteors, fireflies, magnetic, nebula
    case corona, diffraction, polarizer, prism, moire, lensEcho
    case phosphor, tape, dotMatrix, dither, neon, scope
    case gyro, ratchet, iris, louvers, spring, flywheel
    case random
    case reachyOff = "reachy-off"

    enum Category: String, CaseIterable, Identifiable {
        case original = "原有光晕", fluid = "流体", particles = "粒子", optics = "光学"
        case retro = "复古信号", mechanical = "机械", special = "特殊"
        var id: Self { self }
    }

    var id: Self { self }

    static let fixed = allCases.filter { $0.category != .special }

    var category: Category {
        switch self {
        case .inkBloom, .magma, .mercury, .foam, .wavefront, .counterflow: .fluid
        case .satellites, .comet, .meteors, .fireflies, .magnetic, .nebula: .particles
        case .corona, .diffraction, .polarizer, .prism, .moire, .lensEcho: .optics
        case .phosphor, .tape, .dotMatrix, .dither, .neon, .scope: .retro
        case .gyro, .ratchet, .iris, .louvers, .spring, .flywheel: .mechanical
        case .random, .reachyOff: .special
        default: .original
        }
    }

    var title: String {
        switch self {
        case .fog: "烟雾"
        case .classic: "经典光晕"
        case .gameVortex: "游戏涡旋"
        case .gameCut: "游戏斩光"
        case .gameMagic: "游戏法阵"
        case .vector: "自制矢量"
        case .aurora: "极光薄纱"
        case .caustics: "水波焦散"
        case .dust: "浮游星尘"
        case .leak: "镜头漏光"
        case .contours: "地形光纹"
        case .inkBloom: "墨晕扩散"
        case .magma: "熔岩鼓泡"
        case .mercury: "液汞并滴"
        case .foam: "泡沫上浮"
        case .wavefront: "折浪接力"
        case .counterflow: "双流对冲"
        case .satellites: "卫星公转"
        case .comet: "彗尾追光"
        case .meteors: "流星穿越"
        case .fireflies: "萤火聚散"
        case .magnetic: "磁极喷泉"
        case .nebula: "星云塌缩"
        case .corona: "日冕伸缩"
        case .diffraction: "衍射扩圈"
        case .polarizer: "偏振交替"
        case .prism: "棱镜错位"
        case .moire: "莫尔干涉"
        case .lensEcho: "镜片叠影"
        case .phosphor: "磷光残像"
        case .tape: "磁带漂移"
        case .dotMatrix: "点阵接力"
        case .dither: "抖色扩散"
        case .neon: "霓虹描边"
        case .scope: "示波回卷"
        case .gyro: "陀螺反转"
        case .ratchet: "棘轮步进"
        case .iris: "虹膜开合"
        case .louvers: "百叶扫动"
        case .spring: "弹簧压缩"
        case .flywheel: "飞轮回落"
        case .random: "随机光晕"
        case .reachyOff: "Reachy Off"
        }
    }

    var textures: [String] {
        guard category == .original else { return [] }
        switch self {
        case .fog: return ["fog", "fog-lobes", "fog-plume"]
        case .gameVortex: return ["game-vortex"]
        case .vector: return ["vector-shards", "vector-arcs"]
        default: return [rawValue]
        }
    }
}

nonisolated struct HaloChoice: Equatable {
    let style: HaloStyle
    let texture: String

    static func preview(_ style: HaloStyle, warm: Bool = false) -> Self {
        let fixed = style == .random ? (warm ? HaloStyle.aurora : .gameVortex) : style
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
