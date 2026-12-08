import SwiftUI

struct ConsoleGlass: View {
    let reduceTransparency: Bool
    @Environment(\.stageAppearance) private var appearance

    var body: some View {
        let optics = GlassOptics(blur: appearance.blur, transparency: appearance.transparency,
                                 reduceTransparency: reduceTransparency)
        ZStack {
            if optics.materialOpacity > 0 {
                WindowBackdrop(opacity: optics.materialOpacity)
            }
            Color(hex: appearance.windowTint).opacity(optics.tintOpacity)
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}
