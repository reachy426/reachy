nonisolated enum StageDisplayMode: String, Codable, CaseIterable, Identifiable {
    case none, crt, lcd, vhs, vector, arcade, film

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
        }
    }

    var shaderKind: Float? {
        switch self {
        case .lcd: 1
        case .vhs: 2
        case .vector: 3
        case .arcade: 4
        default: nil
        }
    }
}
