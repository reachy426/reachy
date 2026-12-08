import AppKit
import SwiftUI
import Testing

@testable import ReachyConsole

@Suite("Window behavior")
@MainActor
struct ConsoleWindowTests {
    private final class ProbeWindow: NSWindow {
        var reportsKey = true
        var reportsFullScreen = false
        private(set) var fullScreenRequests = 0

        override var isKeyWindow: Bool { reportsKey }
        override var styleMask: StyleMask {
            get { reportsFullScreen ? super.styleMask.union(.fullScreen) : super.styleMask }
            set { super.styleMask = newValue }
        }
        override func toggleFullScreen(_ sender: Any?) { fullScreenRequests += 1 }
    }

    private func makeWindow() -> ProbeWindow {
        ProbeWindow(contentRect: CGRect(x: 0, y: 0, width: 300, height: 200),
                    styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
    }

    @Test func pinOnlyChangesTheAttachedWindowAndRestoresItsLevel() throws {
        let first = makeWindow(), second = makeWindow()
        first.level = .modalPanel
        let observer = FullScreenObserver.ObserverView()
        try #require(first.contentView).addSubview(observer)
        observer.setPinned(true)
        #expect(first.level == .floating)
        #expect(second.level == .normal)
        observer.setPinned(false)
        #expect(first.level == .modalPanel)
        observer.setPinned(true)
        observer.removeFromSuperview()
        #expect(first.level == .modalPanel)
    }

    @Test(arguments: [false, true])
    func launchEntersOnceAndNeverExitsRestoredFullscreen(alreadyFullScreen: Bool) {
        let window = makeWindow()
        window.reportsFullScreen = alreadyFullScreen
        window.reportsKey = false
        let observer = FullScreenObserver.ObserverView()
        var pending = true
        observer.takeLaunchRequest = {
            guard pending else { return false }
            pending = false
            return true
        }
        observer.enterIfRequested(window)
        #expect(window.fullScreenRequests == 0 && pending)
        window.reportsKey = true
        observer.enterIfRequested(window)
        observer.enterIfRequested(window)
        #expect(window.fullScreenRequests == (alreadyFullScreen ? 0 : 1))
        #expect(!pending)
    }

    @Test(arguments: [false, true])
    func fullScreenGlassIsClearAt100PercentWithEitherBlurSetting(capture: Bool) throws {
        var appearance = ConsolePreferences(windowTint: 0x163A57)
        appearance.windowBlur = 1
        appearance.capture = capture
        func sample(_ reduce: Bool) throws -> NSColor {
            let view = ZStack {
                Color(hex: 0xFF0000)
                ConsoleGlass(reduceTransparency: reduce, fullScreen: true)
            }
            .frame(width: 44, height: 44)
            .environment(\.stageAppearance, appearance)
            let image = try #require(ImageRenderer(content: view).cgImage)
            let pixels = NSBitmapImageRep(cgImage: image)
            return try #require(pixels.colorAt(x: 22, y: 22)?.usingColorSpace(.sRGB))
        }
        let clear = try sample(false)
        let solid = try sample(true)
        #expect(clear.redComponent > 0.99 && clear.blueComponent < 0.01)
        #expect(solid.blueComponent > 0.25 && solid.redComponent < 0.12)
    }
}
