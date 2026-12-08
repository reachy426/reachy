import AppKit
import SwiftUI

struct FullScreenObserver: NSViewRepresentable {
    @Binding var fullScreen: Bool

    func makeNSView(context: Context) -> ObserverView { ObserverView() }

    func updateNSView(_ view: ObserverView, context: Context) {
        view.onChange = { fullScreen = $0 }
    }

    final class ObserverView: NSView {
        var onChange: ((Bool) -> Void)?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            let center = NotificationCenter.default
            center.removeObserver(self)
            guard let window else { return }
            applyClearBackground(to: window)
            center.addObserver(self, selector: #selector(entered),
                               name: NSWindow.didEnterFullScreenNotification, object: window)
            center.addObserver(self, selector: #selector(exited),
                               name: NSWindow.didExitFullScreenNotification, object: window)
            // Attaching to a restored window may happen while SwiftUI is updating its body.
            Task { [weak self] in
                guard let self else { return }
                onChange?(self.window?.styleMask.contains(.fullScreen) == true)
            }
        }

        private func applyClearBackground(to window: NSWindow) {
            window.isOpaque = false
            window.backgroundColor = .clear
        }

        @objc private func entered() {
            if let window { applyClearBackground(to: window) }
            onChange?(true)
        }

        @objc private func exited() {
            if let window { applyClearBackground(to: window) }
            onChange?(false)
        }
    }
}

extension FocusedValues {
    @Entry var consoleSettings: Binding<Bool>?
}
