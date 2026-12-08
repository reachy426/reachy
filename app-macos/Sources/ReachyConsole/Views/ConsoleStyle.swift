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
    static let ink = Color(hex: 0x32250F)
    static let muted = Color(hex: 0x65491E)
    static let accent = Color(hex: 0x755010)
    static let panel = Color(hex: 0xFFF8E2).opacity(0.74)
}

struct ConsoleGlass: View {
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    var body: some View {
        GeometryReader { proxy in
            ZStack {
                LinearGradient(colors: [Color(hex: 0xFFE99F), Color(hex: 0xF7BE47), Color(hex: 0xEAB148)],
                               startPoint: .topLeading, endPoint: .bottomTrailing)
                RadialGradient(colors: [Color(hex: 0xE6A22B), .clear],
                               center: UnitPoint(x: 0.52, y: 0.40), startRadius: 16,
                               endRadius: proxy.size.width * 0.48)
                RadialGradient(colors: [Color(hex: 0xFFF6D1), .clear],
                               center: .topTrailing, startRadius: 16, endRadius: proxy.size.width * 0.61)
                if !reduceTransparency {
                    if #available(macOS 26, *) {
                        Rectangle().fill(.clear).glassEffect(.regular, in: Rectangle())
                    } else {
                        Rectangle().fill(.ultraThinMaterial).opacity(0.35)
                    }
                }
            }
        }
    }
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
