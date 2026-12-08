import AppKit
import SwiftUI

struct ConsoleGlass: View {
    let reduceTransparency: Bool
    @Environment(\.stageAppearance) private var appearance

    var body: some View {
        Group {
            if reduceTransparency {
                Color(hex: appearance.windowTint)
            } else if appearance.capture && CGPreflightScreenCaptureAccess() {
                WindowBackdrop(optics: GlassOptics(blur: appearance.blur, transparency: appearance.transparency,
                    tint: appearance.windowTint, captureEnabled: true, reduceTransparency: false))
            } else {
                let mix = NativeGlassMix(blur: appearance.blur, transparency: appearance.transparency)
                ZStack {
                    if mix.material > 0 { NativeGlass(opacity: mix.material) }
                    Color(hex: appearance.windowTint).opacity(mix.tint)
                }
            }
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}
