import AppKit
import SwiftUI

struct FullScreenObserver: NSViewRepresentable {
    @Binding var fullScreen: Bool
    @Binding var launchFullScreen: Bool
    let pinned: Bool

    func makeNSView(context: Context) -> ObserverView { ObserverView() }

    func updateNSView(_ view: ObserverView, context: Context) {
        view.onChange = { value in if fullScreen != value { fullScreen = value } }
        view.takeLaunchRequest = launchFullScreen ? {
            guard launchFullScreen else { return false }
            launchFullScreen = false
            return true
        } : nil
        view.setPinned(pinned)
        view.scheduleLaunch()
    }

    static func dismantleNSView(_ view: ObserverView, coordinator: ()) {
        view.detach()
        view.onChange = nil
        view.takeLaunchRequest = nil
    }

    final class ObserverView: NSView {
        var onChange: ((Bool) -> Void)?
        var takeLaunchRequest: (() -> Bool)?
        private var pinned = false
        private var unpinnedLevel: NSWindow.Level?
        private var enteringFullScreen = false
        private var launchTask: Task<Void, Never>?

        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        override func viewWillMove(toWindow newWindow: NSWindow?) {
            detach()
            super.viewWillMove(toWindow: newWindow)
        }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            guard let window else { return }
            applyClearBackground(to: window)
            applyPin()
            let center = NotificationCenter.default
            center.addObserver(self, selector: #selector(scheduleLaunch),
                               name: NSWindow.didBecomeKeyNotification, object: window)
            center.addObserver(self, selector: #selector(willEnter),
                               name: NSWindow.willEnterFullScreenNotification, object: window)
            center.addObserver(self, selector: #selector(entered),
                               name: NSWindow.didEnterFullScreenNotification, object: window)
            center.addObserver(self, selector: #selector(exited),
                               name: NSWindow.didExitFullScreenNotification, object: window)
            // SwiftUI may still be installing the representable during attachment.
            Task { [weak self, weak window] in
                guard let self, let window, self.window === window else { return }
                onChange?(window.styleMask.contains(.fullScreen))
                scheduleLaunch()
            }
        }

        func detach() {
            NotificationCenter.default.removeObserver(self)
            launchTask?.cancel()
            launchTask = nil
            enteringFullScreen = false
            restoreLevel()
        }

        func setPinned(_ value: Bool) {
            pinned = value
            applyPin()
        }

        private func applyPin() {
            guard let window, !window.styleMask.contains(.fullScreen) else { return }
            if pinned {
                if unpinnedLevel == nil { unpinnedLevel = window.level }
                if window.level != .floating { window.level = .floating }
            } else {
                restoreLevel()
            }
        }

        private func restoreLevel() {
            if let unpinnedLevel { window?.level = unpinnedLevel }
            unpinnedLevel = nil
        }

        @objc func scheduleLaunch() {
            guard launchTask == nil, takeLaunchRequest != nil, let window, window.isKeyWindow else { return }
            launchTask = Task { [weak self, weak window] in
                guard let self, !Task.isCancelled else { return }
                launchTask = nil
                if let window, self.window === window { enterIfRequested(window) }
            }
        }

        func enterIfRequested(_ window: NSWindow) {
            guard window.isKeyWindow, takeLaunchRequest?() == true else { return }
            guard !enteringFullScreen, !window.styleMask.contains(.fullScreen) else { return }
            enteringFullScreen = true
            window.toggleFullScreen(nil)
        }

        private func applyClearBackground(to window: NSWindow) {
            window.isOpaque = false
            window.backgroundColor = .clear
        }

        @objc private func willEnter() {
            enteringFullScreen = true
            restoreLevel()
        }

        @objc private func entered() {
            enteringFullScreen = false
            if let window { applyClearBackground(to: window) }
            onChange?(true)
        }

        @objc private func exited() {
            enteringFullScreen = false
            if let window { applyClearBackground(to: window) }
            applyPin()
            onChange?(false)
        }
    }
}

extension FocusedValues {
    @Entry var consoleSettings: Binding<Bool>?
    @Entry var consolePinned: Binding<Bool>?
    @Entry var consoleInput: Binding<Bool>?
}
