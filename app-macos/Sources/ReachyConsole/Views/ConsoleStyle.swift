import CoreText
import SwiftUI

enum ConsoleAssets {
    static let bundle = Bundle.main.url(forResource: "ReachyConsole_ReachyConsole", withExtension: "bundle")
        .flatMap(Bundle.init(url:)) ?? .module
}

enum ConsoleType {
    private static let latin = ["LibreCaslonText-Regular", "LibreCaslonText-Bold"]
    private static let chinese = ["Sarasa-UI-SC-Regular", "Sarasa-UI-SC-SemiBold"]

    static let bundled: Bool = {
        for (faces, ext) in [(latin, "otf"), (chinese, "ttf")] {
            for face in faces {
                guard let url = ConsoleAssets.bundle.url(forResource: face, withExtension: ext,
                                                         subdirectory: "Fonts") else { return false }
                CTFontManagerRegisterFontsForURL(url as CFURL, .process, nil)
            }
        }
        return (latin + chinese).allSatisfy { name in
            CTFontCopyPostScriptName(CTFontCreateWithName(name as CFString, 14, nil)) as String == name
        }
    }()

    private static let descriptors: [CTFontDescriptor] = zip(latin, chinese).map { latin, chinese in
        // Core Text shapes mixed-language runs and falls back to the system for emoji.
        let sarasa = CTFontDescriptorCreateWithNameAndSize(chinese as CFString, 0)
        return CTFontDescriptorCreateWithAttributes([
            kCTFontNameAttribute: latin,
            kCTFontCascadeListAttribute: [sarasa],
        ] as CFDictionary)
    }

    static func face(_ size: CGFloat, medium: Bool) -> CTFont? {
        guard bundled else { return nil }
        return CTFontCreateWithFontDescriptor(descriptors[medium ? 1 : 0], size, nil)
    }
}

enum ConsolePalette {
    static let smoke = Color(hex: 0x15161A)
    static let ink = Color(hex: 0xF7F4EE)
    static let muted = Color(hex: 0xD6CFC1)
    static let accent = Color(hex: 0xEAC988)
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
        modifier(ConsoleTypography(size: size, medium: medium, style: style))
    }

    func selectionBubble(_ selected: Bool) -> some View {
        modifier(SelectionBubble(selected: selected))
    }
}

private struct SelectionBubble: ViewModifier {
    let selected: Bool
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    func body(content: Content) -> some View {
        if #available(macOS 26, *), !reduceTransparency {
            content.glassEffect(selected ? .regular.interactive() : .identity, in: Capsule())
        } else {
            content.background(selected ? Color(hex: 0x45454D) : .clear, in: Capsule())
        }
    }
}

private struct ConsoleTypography: ViewModifier {
    @ScaledMetric private var size: CGFloat
    let medium: Bool

    init(size: CGFloat, medium: Bool, style: Font.TextStyle) {
        _size = ScaledMetric(wrappedValue: size, relativeTo: style)
        self.medium = medium
    }

    func body(content: Content) -> some View {
        let font = ConsoleType.face(size, medium: medium).map { Font($0) }
        content.font(font ?? .system(size: size, weight: medium ? .medium : .regular))
    }
}
