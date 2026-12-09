import SwiftUI

/// Only the stage image is sampled. Subtitles and controls stay sharp.
struct StageDisplayOptics: ViewModifier {
    let mode: StageDisplayMode
    var kick: MusicStageBeat.Pulse?
    var preview = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    private static let shaders = ShaderLibrary.bundle(ConsoleAssets.bundle)

    func body(content: Content) -> some View {
        if let kind = mode.shaderKind {
            if mode.animates && !reduceMotion {
                StageFrames(interval: 1.0 / 30, paused: false) { date in
                    filtered(content, kind: kind, frame: .resolve(mode: mode, at: date, reduceMotion: false,
                                                                  kick: kick, preview: preview))
                }
            } else {
                filtered(content, kind: kind, frame: .still)
            }
        } else {
            content
        }
    }

    private func filtered(_ content: Content, kind: Float, frame: StageOpticsFrame) -> some View {
        content.layerEffect(Self.shaders.stageDisplay(.boundingRect, .float(kind), .float(frame.time), .float(frame.hit)),
                            maxSampleOffset: CGSize(width: mode.sampleReach, height: mode.sampleReach))
    }
}

nonisolated struct StageOpticsFrame: Equatable {
    let time: Float
    let hit: Float

    static let still = Self(time: 0, hit: 0)

    static func resolve(mode: StageDisplayMode, at date: Date, reduceMotion: Bool,
                        kick: MusicStageBeat.Pulse? = nil, preview: Bool = false) -> Self {
        guard mode.animates, !reduceMotion else { return .still }
        let clock = date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 240)
        guard mode == .jelly else { return Self(time: Float(clock), hit: 0) }
        let wobble: Double
        if let kick {
            wobble = recoil(age: date.timeIntervalSince(kick.at), strength: kick.strength)
        } else {
            wobble = preview ? recoil(age: clock.truncatingRemainder(dividingBy: 2.4), strength: 0.92) : 0
        }
        return Self(time: Float(clock), hit: Float(wobble))
    }

    static func recoil(age: TimeInterval, strength: Double) -> Double {
        guard (0..<0.48).contains(age) else { return 0 }
        let p = age / 0.48
        return min(1, max(0, strength)) * min(1, age / 0.024) * pow(1 - p, 1.65) * cos(4 * .pi * p - 0.44)
    }
}

extension Locale {
    func stageEffect(_ key: String) -> String {
        guard language.languageCode?.identifier != "zh" else { return key }
        return ConsoleAssets.bundle.localizedString(forKey: key, value: ui(key), table: "StageEffects")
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
