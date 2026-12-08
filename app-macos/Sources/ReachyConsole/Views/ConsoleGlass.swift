import AppKit
import SwiftUI

struct ConsoleGlass: View {
    let reduceTransparency: Bool
    var fullScreen = false
    @Environment(\.stageAppearance) private var appearance

    var body: some View {
        Group {
            if reduceTransparency {
                Color(hex: appearance.windowTint)
            } else if fullScreen {
                // 全屏的 behind-window 材质是 WindowServer 的大头：任何桌面重绘都要
                // 重算整屏模糊。这里退化成两层静态渐变，肉眼几乎看不出差别。
                ZStack {
                    Color(hex: appearance.windowTint)
                    LinearGradient(colors: [.white.opacity(0.05), .clear, .black.opacity(0.16)],
                                   startPoint: .top, endPoint: .bottom)
                }
                .opacity(1 - min(1, max(0, appearance.transparency)))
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
