import AppKit
import SwiftUI

/// Pai-style native material, with adjustable visibility and independent tint.
struct NativeGlass: NSViewRepresentable {
    let opacity: Double

    func makeNSView(context: Context) -> Material { Material() }
    func updateNSView(_ view: Material, context: Context) { view.alphaValue = opacity }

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

nonisolated struct NativeGlassMix {
    let material: Double
    let tint: Double

    init(blur: Double, transparency: Double) {
        let backing = 1 - min(1, max(0, transparency))
        material = min(1, max(0, blur)) * min(1, backing / 0.20)
        tint = backing * (1 - material * 0.40)
    }
}
