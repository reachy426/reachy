import SwiftUI

enum ConsoleAssets {
    static let bundle = Bundle.main.url(forResource: "ReachyConsole_ReachyConsole", withExtension: "bundle")
        .flatMap(Bundle.init(url:)) ?? .module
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
        content.font(.system(size: size, weight: medium ? .medium : .regular))
    }
}
