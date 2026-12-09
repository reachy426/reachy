import Foundation

nonisolated enum CaptionInk: String, Codable, CaseIterable, Identifiable {
    case original, fine, heavy, sticker, doubleOutline, hollow, metal, neon, handDrawn, worn
    var id: Self { self }

    var title: String {
        switch self {
        case .original: "默认"
        case .fine: "细描边"
        case .heavy: "粗描边"
        case .sticker: "贴纸边"
        case .doubleOutline: "双色双层"
        case .hollow: "空心描边"
        case .metal: "金属渐变"
        case .neon: "霓虹柔光"
        case .handDrawn: "手绘边"
        case .worn: "破损墨边"
        }
    }
}

nonisolated enum CaptionBorder: String, Codable, CaseIterable, Identifiable {
    case none, rectangle, rounded, leading, underline, corners, doubleLine, dashed
    var id: Self { self }

    var title: String {
        switch self {
        case .none: "无边框"
        case .rectangle: "直角框"
        case .rounded: "圆角框"
        case .leading: "侧线"
        case .underline: "底线"
        case .corners: "四角标"
        case .doubleLine: "双线框"
        case .dashed: "虚线框"
        }
    }
}

nonisolated struct CaptionLook: Codable, Equatable {
    var ink = CaptionInk.original
    var border = CaptionBorder.none
    var drawBorder = false
}

nonisolated struct CaptionLooks: Codable, Equatable {
    var transcript = CaptionLook()
    var reply = CaptionLook()
    var lyric = CaptionLook()
}

extension ConsolePreferences {
    nonisolated var captionLooks: CaptionLooks {
        get { savedCaptionLooks ?? .init() }
        set { savedCaptionLooks = newValue }
    }
}
