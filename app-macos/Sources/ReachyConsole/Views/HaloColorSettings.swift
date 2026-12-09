import AppKit
import SwiftUI

struct HaloColorSettings: View {
    @Environment(\.locale) private var locale
    var color: Binding<UInt32>?
    @Binding var effect: HaloColorEffect

    var body: some View {
        if let color {
            ColorPicker(locale.ui("Reachy Off 光晕颜色"), selection: Binding(
                get: { Color(hex: color.wrappedValue) }, set: { if let rgb = $0.consoleRGB { color.wrappedValue = rgb } }
            ), supportsOpacity: false)
        }
        Toggle(locale.ui("炫彩"), isOn: Binding(get: { effect != .fixed }, set: { effect = $0 ? .flow : .fixed }))
            .toggleStyle(.switch)
        if effect != .fixed {
            Picker(locale.ui("炫彩模式"), selection: $effect) {
                Text(locale.ui("Kick 换色")).tag(HaloColorEffect.kick)
                Text(locale.ui("流动渐变")).tag(HaloColorEffect.flow)
            }
            .pickerStyle(.segmented)
            Text(locale.ui("播放时以专辑封面主色为主；无封面时使用所选颜色。"))
                .font(.caption).foregroundStyle(.secondary)
        }
    }
}

struct HaloPalette {
    let main: Color
    let accents: [Color]

    init(rgb: UInt32) {
        let main = Color(hex: rgb)
        self.main = main
        let color = NSColor(srgbRed: Double((rgb >> 16) & 255) / 255, green: Double((rgb >> 8) & 255) / 255,
                            blue: Double(rgb & 255) / 255, alpha: 1)
        let hue = color.saturationComponent < 0.08 ? 0.60 : color.hueComponent
        let accents = [-0.18, 0.12, 0.24].map { shift in
            Color(hue: (hue + shift + 1).truncatingRemainder(dividingBy: 1),
                  saturation: max(0.59, color.saturationComponent), brightness: max(0.78, color.brightnessComponent))
        }
        self.accents = accents.map { main.mix(with: $0, by: 0.62) }
    }

    func kickColor(_ index: Int?) -> Color {
        let colors = [main, accents[0], accents[1], main, accents[2], accents[1]]
        guard let index, index >= 0 else { return main }
        return colors[(index % colors.count + 1) % colors.count]
    }

    func gradient(angle: Double) -> AngularGradient {
        AngularGradient(stops: [
            .init(color: main, location: 0), .init(color: main, location: 0.43),
            .init(color: accents[0], location: 0.56), .init(color: accents[1], location: 0.69),
            .init(color: accents[2], location: 0.81), .init(color: main, location: 0.94),
            .init(color: main, location: 1),
        ], center: .center, angle: .degrees(angle))
    }
}
