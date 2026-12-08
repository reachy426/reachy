import AppKit
import SwiftUI

/// Static, neutral-black raster. It darkens lit pixels but cannot lift OLED black.
struct CRTStageSurface: View {
    var oledBlack = false

    private static let raster: CGImage = {
        let bytes = Data([0, 0, 0, 72, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
        return CGImage(width: 1, height: 4, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: 4,
                       space: CGColorSpace(name: CGColorSpace.sRGB)!,
                       bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
                       provider: CGDataProvider(data: bytes as CFData)!, decode: nil,
                       shouldInterpolate: false, intent: .defaultIntent)!
    }()

    var body: some View {
        Image(decorative: Self.raster, scale: 1)
            .resizable(resizingMode: .tile)
            .interpolation(.none)
            .accessibilityHidden(true)
            .allowsHitTesting(false)
    }
}
