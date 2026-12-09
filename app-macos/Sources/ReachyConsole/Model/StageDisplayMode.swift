nonisolated enum StageDisplayMode: String, Codable, CaseIterable, Identifiable {
    case none, crt, lcd, vhs, vector, arcade, film
    case loupe, cylinder, prism, kaleidoscope, honeycomb, lenticular, water, jelly, frost, iridescent

    enum Family: String, CaseIterable, Identifiable {
        case retro = "复古显示", optics = "光学透镜", material = "流体与材质"
        var id: Self { self }

        var modes: [StageDisplayMode] {
            switch self {
            case .retro: [.crt, .lcd, .vhs, .vector, .arcade, .film]
            case .optics: [.loupe, .cylinder, .prism, .kaleidoscope, .honeycomb, .lenticular]
            case .material: [.water, .jelly, .frost, .iridescent]
            }
        }
    }

    var id: Self { self }

    var title: String {
        switch self {
        case .none: "原样"
        case .crt: "CRT 显像管"
        case .lcd: "掌机 LCD"
        case .vhs: "VHS 磁带"
        case .vector: "矢量荧光"
        case .arcade: "街机像素"
        case .film: "8mm 胶片"
        case .loupe: "巡游凸镜"
        case .cylinder: "旋转柱镜"
        case .prism: "三棱镜游光"
        case .kaleidoscope: "三叶万花镜"
        case .honeycomb: "蜂巢碎晶"
        case .lenticular: "翻面光栅"
        case .water: "水面涟漪"
        case .jelly: "果冻余振"
        case .frost: "磨砂雾窗"
        case .iridescent: "流动油膜"
        }
    }

    var animates: Bool {
        switch self {
        case .none, .lcd, .vector, .arcade, .film: false
        default: true
        }
    }

    var sampleReach: Double {
        switch self {
        case .kaleidoscope: 184
        case .crt: 8
        case .lcd, .vhs, .vector, .arcade: 16
        default: 32
        }
    }

    var shaderKind: Float? {
        switch self {
        case .lcd: 1
        case .vhs: 2
        case .vector: 3
        case .arcade: 4
        case .crt: 5
        case .loupe: 6
        case .cylinder: 7
        case .prism: 8
        case .kaleidoscope: 9
        case .honeycomb: 10
        case .lenticular: 11
        case .water: 12
        case .jelly: 13
        case .frost: 14
        case .iridescent: 15
        case .none, .film: nil
        }
    }
}
