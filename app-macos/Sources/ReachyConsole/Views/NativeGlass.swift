import AppKit
import SwiftUI

/// The native lens stays at full strength; the paper above it controls exposure.
struct NativeGlass: NSViewRepresentable {
    func makeNSView(context: Context) -> Material { Material() }
    func updateNSView(_ view: Material, context: Context) {}

    final class Material: NSVisualEffectView {
        override init(frame: NSRect) {
            super.init(frame: frame)
            material = .underWindowBackground
            blendingMode = .behindWindow
            state = .followsWindowActiveState
        }

        required init?(coder: NSCoder) { nil }
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
    }
}
