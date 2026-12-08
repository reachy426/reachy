import AppKit
import SwiftUI

struct WindowControlHover: NSViewRepresentable {
    let enabled: Bool
    @Binding var settingsVisible: Bool

    func makeNSView(context: Context) -> ZoneView { ZoneView() }
    func updateNSView(_ view: ZoneView, context: Context) {
        view.onSettings = { settingsVisible = $0 }
        if view.enabled != enabled { view.enabled = enabled; view.updateTrackingAreas() }
    }
    static func dismantleNSView(_ view: ZoneView, coordinator: ()) { view.showLights(true) }

    final class ZoneView: NSView {
        var enabled = false
        var onSettings: ((Bool) -> Void)?
        private var zones: [NSTrackingArea] = []
        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        override func updateTrackingAreas() {
            for zone in zones { removeTrackingArea(zone) }
            zones.removeAll()
            super.updateTrackingAreas()
            guard enabled, bounds.width > 0 else { showLights(true); return }
            let options: NSTrackingArea.Options = [.mouseEnteredAndExited, .activeInKeyWindow]
            for (key, x) in [("lights", 0.0), ("settings", max(0, bounds.width - 88))] {
                let rect = CGRect(x: x, y: max(0, bounds.height - 54), width: 88, height: 54)
                let zone = NSTrackingArea(rect: rect, options: options, owner: self, userInfo: ["zone": key])
                addTrackingArea(zone)
                zones.append(zone)
            }
            let point = window.map { convert($0.mouseLocationOutsideOfEventStream, from: nil) } ?? .zero
            let key = window?.isKeyWindow == true
            showLights(!key || zones.first?.rect.contains(point) == true)
            let settings = key && zones.last?.rect.contains(point) == true
            Task { @MainActor [weak self] in self?.onSettings?(settings) }
        }

        override func viewWillMove(toWindow newWindow: NSWindow?) {
            NotificationCenter.default.removeObserver(self)
            showLights(true)
            super.viewWillMove(toWindow: newWindow)
        }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let window {
                for name in [NSWindow.didBecomeKeyNotification, NSWindow.didResignKeyNotification] {
                    NotificationCenter.default.addObserver(self, selector: #selector(keyWindowChanged), name: name, object: window)
                }
            }
            updateTrackingAreas()
        }

        @objc private func keyWindowChanged() { updateTrackingAreas() }

        func showLights(_ show: Bool) {
            let visible = show || window?.styleMask.contains(.fullScreen) == true
            for kind: NSWindow.ButtonType in [.closeButton, .miniaturizeButton, .zoomButton] {
                window?.standardWindowButton(kind)?.alphaValue = visible ? 1 : 0
            }
        }

        override func mouseEntered(with event: NSEvent) { update(event, visible: true) }
        override func mouseExited(with event: NSEvent) { update(event, visible: false) }
        private func update(_ event: NSEvent, visible: Bool) {
            if event.trackingArea?.userInfo?["zone"] as? String == "lights" { showLights(visible) }
            else { onSettings?(visible) }
        }
    }
}
