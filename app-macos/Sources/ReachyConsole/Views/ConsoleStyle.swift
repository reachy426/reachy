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

enum ConsolePalette {
    static let smoke = Color(hex: 0x15161A)
    static let ink = Color(hex: 0xF7F4EE)
    static let muted = Color(hex: 0xD6CFC1)
    static let accent = Color(hex: 0xEAC988)
    static let panel = Color.white.opacity(0.07)
}

extension Color {
    init(hex: UInt32) {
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
