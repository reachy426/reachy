import AppKit
import SwiftUI

struct ConsoleGlass: View {
    let reduceTransparency: Bool

    var body: some View {
        GeometryReader { proxy in
            ZStack {
                if !reduceTransparency { WindowBackdrop() }
                ConsolePalette.smoke.opacity(reduceTransparency ? 1 : 0.43)
                RadialGradient(colors: [ConsolePalette.accent.opacity(0.09), .clear],
                               center: UnitPoint(x: 0.31, y: 0), startRadius: 8,
                               endRadius: proxy.size.width * 0.62)
            }
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}

struct WindowBackdrop: NSViewRepresentable {
    func makeNSView(context: Context) -> NSVisualEffectView { Self.makeBackdrop() }
    func updateNSView(_ view: NSVisualEffectView, context: Context) {}

    static func makeBackdrop() -> NSVisualEffectView {
        let backdrop = NSVisualEffectView()
        backdrop.blendingMode = .behindWindow
        backdrop.material = .hudWindow
        backdrop.state = .active
        backdrop.appearance = NSAppearance(named: .darkAqua)
        if #available(macOS 26, *) {
            // The clear glass shapes the light; the HUD material supplies desktop blur.
            let glass = NSGlassEffectView(frame: backdrop.bounds)
            glass.style = .clear
            glass.cornerRadius = 0 // The window owns its outer corners.
            glass.autoresizingMask = [.width, .height]
            backdrop.addSubview(glass)
        }
        return backdrop
    }
}
