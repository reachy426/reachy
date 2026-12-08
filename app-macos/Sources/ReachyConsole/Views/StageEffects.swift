import AppKit
import SwiftUI

struct StageEffects: ViewModifier {
    @Environment(\.stageFullScreen) private var fullScreen
    let radius: CGFloat
    let time: Double
    let signal: Double
    let glitch: Bool
    let stripe: Bool
    let reduced: Bool

    func body(content: Content) -> some View {
        content
            .background {
                if stripe, !reduced {
                    // 全屏零模糊：只留偏移的色偏副本
                    content.colorMultiply(Color(hex: 0x88F0CF))
                        .modifier(StripeBlur(radius: min(3, radius * 0.039), enabled: !fullScreen))
                        .offset(x: 1.5).opacity(0.44)
                }
            }
            .overlay {
                let tear = glitch ? Self.strength(at: time, signal: signal, reduced: reduced) : 0
                if tear > 0.02 {
                    ForEach(0..<3) { i in
                        let offset = (i.isMultiple(of: 2) ? 1.0 : -1.0) * radius * (0.06 + 0.23 * tear)
                        let y = Double(i - 1) * radius * 0.37 + radius * 0.18 * sin(floor(time * 8))
                        content
                            .colorMultiply(Color(hex: i == 1 ? 0xFF518E : 0x4BF0EA))
                            .offset(x: offset)
                            .mask { Rectangle().frame(height: radius * (i == 1 ? 0.088 : 0.042)).offset(y: y) }
                            .opacity(0.72 + tear * 0.21)
                    }
                }
            }
            .overlay {
                if stripe {
                    // 之前每帧重建一条 height/4 段 Path 再描边；换成 1×4 的静态贴图，
                    // 扫描线只做一次纹理平铺。
                    Image(decorative: Self.scanlines, scale: 1)
                        .resizable(resizingMode: .tile)
                        .interpolation(.none)
                        .mask { content }
                        .allowsHitTesting(false)
                }
            }
    }

    /// 全屏时不加高斯，其它情况保持原来的 3px 软边。
    private struct StripeBlur: ViewModifier {
        let radius: CGFloat
        let enabled: Bool

        func body(content: Content) -> some View {
            if enabled { content.blur(radius: radius) } else { content }
        }
    }

    /// 4 行一条：黑 46% 不透明，其余透明。
    private static let scanlines: CGImage = {
        let bytes = Data([0, 0, 0, 117, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
        return CGImage(width: 1, height: 4, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: 4,
                       space: CGColorSpace(name: CGColorSpace.sRGB)!,
                       bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
                       provider: CGDataProvider(data: bytes as CFData)!, decode: nil,
                       shouldInterpolate: false, intent: .defaultIntent)!
    }()

    nonisolated static func strength(at time: Double, signal: Double, reduced: Bool = false) -> Double {
        guard !reduced else { return 0 }
        // Short, local signal breaks. Never flash the whole stage.
        let clock = max(0, time).truncatingRemainder(dividingBy: 5.7)
        let flick = max(0, 1 - abs(clock - 1.27) / 0.075)
                 + max(0, 1 - abs(clock - 4.12) / 0.09)
        return min(1, flick * 0.61 + max(0, signal - 0.24) * 1.2)
    }
}
