import AppKit
import SwiftUI
import Testing
@testable import ReachyConsole

struct HaloColorTests {
    @Test func independentHaloPreferencesRoundTrip() throws {
        let legacy = try JSONDecoder().decode(GlyphProfile.self, from: Data("""
            {"mark":"fractured","motion":"voice","speed":1,"glitch":false,"stripe":false,"halo":"fog"}
            """.utf8))
        #expect(legacy.haloEffect == .fixed)
        var preferences = ConsolePreferences(reachyOffColor: 0x117744)
        #expect(preferences.offHaloRGB == preferences.offRGB)
        preferences.offHaloRGB = 0xAA2288
        preferences.offGlyph.haloEffect = .kick
        preferences.onGlyph.haloEffect = .flow
        let saved = try JSONDecoder().decode(ConsolePreferences.self, from: JSONEncoder().encode(preferences))
        #expect(saved.offRGB == 0x117744 && saved.offHaloRGB == 0xAA2288)
        #expect(saved.offGlyph.haloEffect == .kick && saved.onGlyph.haloEffect == .flow)
    }

    @Test @MainActor func coverExtractionFavorsMainColorAndOfflineOnlyBlocksRemote() throws {
        let renderer = ImageRenderer(content: HStack(spacing: 0) {
            Color(hex: 0x2358CF).frame(width: 34)
            Color(hex: 0xDD3322).frame(width: 6)
        }.frame(height: 40))
        let image = try #require(renderer.cgImage)
        let png = try #require(NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]))
        #expect(AlbumCover.dominant(in: png) == 0x2358CF)
        #expect(AlbumCover.Source(.string("https://i.scdn.co/image/test"))?.available(offline: true) == nil)
        #expect(AlbumCover.Source(.string("https://i.scdn.co.example/image/test")) == nil)
        let local = AlbumCover.Source(.array([.string("Song"), .string("Artist"), .string("Album")]))
        #expect(local?.available(offline: true) == .music(title: "Song", artist: "Artist", album: "Album"))
    }

    @Test @MainActor func kickChangesWholeColorAndFlowPaintsSeveralAtOnce() throws {
        let palette = HaloPalette(rgb: 0x4D8EE0)
        #expect(palette.kickColor(nil) == palette.main)
        for index in 1..<16 {
            #expect(palette.kickColor(index) != palette.kickColor(index - 1))
        }
        let light = HaloLight(frame: HaloMotion.preview.frame(at: 0), radius: 58, warm: false,
                              choice: .preview(.reachyOff))
        let renderer = ImageRenderer(content: palette.gradient(angle: 0).mask { light }.frame(width: 200, height: 200))
        let bitmap = NSBitmapImageRep(cgImage: try #require(renderer.cgImage))
        var hues = Set<Int>()
        for x in stride(from: 14, to: 187, by: 2) {
            for y in stride(from: 14, to: 187, by: 2) {
                guard let color = bitmap.colorAt(x: x, y: y)?.usingColorSpace(.sRGB),
                      color.alphaComponent > 0.55 else { continue }
                hues.insert(Int(color.hueComponent * 24))
            }
        }
        #expect(hues.count >= 3)
    }
}
