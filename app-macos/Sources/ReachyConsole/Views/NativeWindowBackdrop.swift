import AppKit
import SwiftUI

/// Like Pai, let the window server do the blur. No capture buffers or update loop.
struct WindowBackdrop: NSViewRepresentable {
    let opacity: Double

    func makeNSView(context: Context) -> NSVisualEffectView { Self.makeBackdrop() }

    func updateNSView(_ view: NSVisualEffectView, context: Context) {
        view.alphaValue = opacity
    }

    static func makeBackdrop() -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = .underWindowBackground
        view.blendingMode = .behindWindow
        view.state = .followsWindowActiveState
        return view
    }
}
