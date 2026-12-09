import SwiftUI

/// Only the stage image is sampled. Subtitles and controls stay sharp.
struct StageDisplayOptics: ViewModifier {
    let mode: StageDisplayMode
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    private static let shaders = ShaderLibrary.bundle(ConsoleAssets.bundle)

    func body(content: Content) -> some View {
        if let kind = mode.shaderKind {
            if mode == .vhs && !reduceMotion {
                StageFrames(interval: 1.0 / 30, paused: false) { date in
                    filtered(content, kind: kind, time: date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 240))
                }
            } else {
                filtered(content, kind: kind, time: 0)
            }
        } else {
            content
        }
    }

    private func filtered(_ content: Content, kind: Float, time: Double) -> some View {
        content.layerEffect(Self.shaders.stageDisplay(.float(kind), .float(Float(time))),
                            maxSampleOffset: CGSize(width: 16, height: 6))
    }
}

/// Neutral textures darken the stage without lifting the black level.
struct StageDisplaySurface: View {
    let mode: StageDisplayMode

    var body: some View {
        Group {
            switch mode {
            case .crt:
                CRTStageSurface()
            case .lcd:
                tile(Self.matrix)
            case .vhs:
                tile(Self.tape)
            case .film:
                GeometryReader { proxy in
                    tile(Self.grain)
                        .overlay {
                            RadialGradient(colors: [.clear, .black.opacity(0.46)], center: .center,
                                           startRadius: min(proxy.size.width, proxy.size.height) * 0.26,
                                           endRadius: hypot(proxy.size.width, proxy.size.height) * 0.50)
                        }
                }
            default:
                EmptyView()
            }
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }

    private func tile(_ texture: CGImage) -> some View {
        Image(decorative: texture, scale: 1).resizable(resizingMode: .tile).interpolation(.none)
    }

    private static let matrix = raster(width: 3, height: 3) { x, y in x == 2 || y == 2 ? 35 : 0 }
    private static let tape = raster(width: 1, height: 5) { _, y in y == 4 ? 25 : 0 }
    private static let grain = raster(width: 113, height: 127) { x, y in
        var hash = UInt32(x + y * 113) &* 0x9E37_79B9
        hash = (hash ^ (hash >> 16)) &* 0x85EB_CA6B
        return UInt8((hash >> 26) & 31)
    }

    private static func raster(width: Int, height: Int, shade: (Int, Int) -> UInt8) -> CGImage {
        var pixels = [UInt8](repeating: 0, count: width * height * 4)
        for y in 0..<height {
            for x in 0..<width { pixels[(y * width + x) * 4 + 3] = shade(x, y) }
        }
        return CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: width * 4,
                       space: CGColorSpaceCreateDeviceRGB(),
                       bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
                       provider: CGDataProvider(data: Data(pixels) as CFData)!, decode: nil,
                       shouldInterpolate: false, intent: .defaultIntent)!
    }
}
