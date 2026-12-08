import AppKit
import Foundation
import SwiftUI
import Testing

@testable import ReachyConsole

@Suite("CRT stage and OLED")
struct CRTStageTests {
    @Test func oldCRTPreferenceBecomesStripeOnly() throws {
        var legacy = ConsolePreferences()
        legacy.markCRT = true
        let decoded = try JSONDecoder().decode(ConsolePreferences.self, from: JSONEncoder().encode(legacy))
        #expect(decoded.stripe && !decoded.crt && !decoded.oledBlack)
    }

    @Test @MainActor func rasterReachesBeyondTheGlyph() throws {
        let view = ZStack {
            Color(white: 0.70)
            Circle().fill(.white).frame(width: 20, height: 20)
            CRTStageSurface(oledBlack: false)
        }
        .frame(width: 240, height: 160)
        let raster = NSBitmapImageRep(cgImage: try #require(ImageRenderer(content: view).cgImage))
        let samples = try (72...88).map { y in
            try #require(raster.colorAt(x: 54, y: y)?.usingColorSpace(.sRGB)).greenComponent
        }
        #expect((samples.max() ?? 0) - (samples.min() ?? 0) > 0.10)
        for y in [16, 17, 18, 19] {
            let left = try #require(raster.colorAt(x: 12, y: y)?.usingColorSpace(.sRGB))
            let right = try #require(raster.colorAt(x: 220, y: y)?.usingColorSpace(.sRGB))
            #expect(abs(left.greenComponent - right.greenComponent) < 0.01)
        }
    }

    @Test(arguments: [false, true]) @MainActor
    func oledBlackIsExclusiveToFullScreenStage(crtEnabled: Bool) throws {
        var preferences = ConsolePreferences(windowTint: 0x474D54)
        preferences.oledBlack = true
        preferences.crt = crtEnabled
        let model = AppModel(preferences: preferences)
        let width = 880, height = 640
        func render(fullScreen: Bool, settings: Bool) throws -> NSBitmapImageRep {
            let stage = ConsoleSurface(showSettings: .constant(settings), selection: .constant(.overview),
                                       fullScreen: fullScreen, reduceTransparency: true)
                .environment(model)
                .frame(width: CGFloat(width), height: CGFloat(height))
            return NSBitmapImageRep(cgImage: try #require(ImageRenderer(content: stage).cgImage))
        }
        let oled = try render(fullScreen: true, settings: false)
        for (x, y) in [(20, 20), (width - 20, 20), (20, height / 2), (width - 20, height - 20)] {
            let pixel = try #require(oled.colorAt(x: x, y: y)?.usingColorSpace(.sRGB))
            #expect(pixel.alphaComponent == 1 && pixel.redComponent == 0 && pixel.greenComponent == 0 && pixel.blueComponent == 0,
                    "Stage pixel (\(x), \(y)): \(pixel)")
        }
        for alt in [try render(fullScreen: false, settings: false), try render(fullScreen: true, settings: true)] {
            let pixel = try #require(alt.colorAt(x: width - 22, y: height - 22)?.usingColorSpace(.sRGB))
            #expect(pixel.redComponent > 0.04 || pixel.blueComponent > 0.04)
        }
    }
}
