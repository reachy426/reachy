import CoreText
import SwiftUI

enum ConsoleAssets {
    static let bundle = Bundle.main.url(forResource: "ReachyConsole_ReachyConsole", withExtension: "bundle")
        .flatMap(Bundle.init(url:)) ?? .module
}

/// The bundled CN cut includes Latin, so one font shapes mixed-language runs.
enum ConsoleType {
    private static let faces = ["SourceHanSansCN-Regular", "SourceHanSansCN-Medium"]
    private static let registered: Bool = {
        for face in faces {
            guard let url = ConsoleAssets.bundle.url(forResource: face, withExtension: "otf",
                                              subdirectory: "Fonts") else { return false }
            CTFontManagerRegisterFontsForURL(url as CFURL, .process, nil)
        }
        return faces.allSatisfy { name in
            CTFontCopyPostScriptName(CTFontCreateWithName(name as CFString, 14, nil)) as String == name
        }
    }()

    static var bundled: Bool { registered }

    static func font(_ size: CGFloat, medium: Bool = false,
                     relativeTo style: Font.TextStyle = .body) -> Font {
        if registered { return .custom(faces[medium ? 1 : 0], size: size, relativeTo: style) }
        return .system(size: size, weight: medium ? .medium : .regular)
    }
}

struct ConsolePalette {
    let dark: Bool
    var canvas: Color { dark ? Color(hex: 0x181517) : Color(hex: 0xF5F2ED) }
    var ink: Color { dark ? Color(hex: 0xF5EEE8) : Color(hex: 0x242021) }
    var muted: Color { dark ? Color(hex: 0xC0AAA3) : Color(hex: 0x655451) }
    var accent: Color { dark ? Color(hex: 0xECA581) : Color(hex: 0x974229) }
    var panel: Color { dark ? Color(hex: 0x242022) : Color(hex: 0xFFFCF8) }
    var rule: Color { ink.opacity(dark ? 0.13 : 0.12) }
}

extension Color {
    fileprivate init(hex: UInt32) {
        self.init(red: Double(hex >> 16) / 255, green: Double(hex >> 8 & 255) / 255,
                  blue: Double(hex & 255) / 255)
    }
}

extension View {
    func consoleFont(_ size: CGFloat, medium: Bool = false,
                     relativeTo style: Font.TextStyle = .body) -> some View {
        font(ConsoleType.font(size, medium: medium, relativeTo: style))
    }
}
