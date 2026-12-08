import SwiftUI

struct ConsoleGlass: View {
    let reduceTransparency: Bool
    @Environment(\.stageAppearance) private var appearance

    var body: some View {
        Group {
            if reduceTransparency {
                Color(hex: appearance.windowTint)
            } else {
                WindowBackdrop(optics: GlassOptics(blur: appearance.blur, transparency: appearance.transparency,
                    tint: appearance.windowTint, captureEnabled: appearance.capture, reduceTransparency: false))
            }
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}
