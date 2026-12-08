import AppKit
import SwiftUI

struct ConsoleGlass: View {
    let reduceTransparency: Bool
    @Environment(\.stageAppearance) private var appearance

    var body: some View {
        GeometryReader { proxy in
            ZStack {
                if !reduceTransparency { WindowBackdrop(style: appearance.glass) }
                ConsolePalette.smoke.opacity(reduceTransparency ? 1 : 1 - min(0.78, max(0, appearance.transparency)))
                let tintStrength = appearance.windowTint == ConsolePreferences().windowTint ? 0.09 : 0.22
                RadialGradient(colors: [Color(hex: appearance.windowTint).opacity(tintStrength), .clear],
                               center: UnitPoint(x: 0.31, y: 0), startRadius: 8,
                               endRadius: proxy.size.width * 0.62)
            }
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}

struct WindowBackdrop: NSViewRepresentable {
    var style = ConsolePreferences.Glass.standard

    func makeNSView(context: Context) -> NSVisualEffectView { Self.makeBackdrop() }
    func updateNSView(_ view: NSVisualEffectView, context: Context) {
        switch style {
        case .clear: view.material = .popover
        case .standard: view.material = .hudWindow
        case .frosted: view.material = .fullScreenUI
        }
        if #available(macOS 26, *), let glass = view.subviews.first as? NSGlassEffectView {
            glass.style = style == .frosted ? .regular : .clear
        }
    }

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
