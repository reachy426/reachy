import AppKit
import SwiftUI

struct WindowControlHover: NSViewRepresentable {
    let enabled: Bool
    @Binding var visible: Set<StageCorner>

    func makeNSView(context: Context) -> ZoneView { ZoneView() }
    func updateNSView(_ view: ZoneView, context: Context) {
        view.onVisibility = { visible = $0 }
        if view.enabled != enabled { view.enabled = enabled; view.updateTrackingAreas() }
    }
    static func dismantleNSView(_ view: ZoneView, coordinator: ()) { view.stop() }

    final class ZoneView: NSView {
        static let hideDelay: Duration = .milliseconds(700)
        var delay = hideDelay
        var enabled = false
        var onVisibility: ((Set<StageCorner>) -> Void)?
        private var areas: [NSTrackingArea] = []
        private var hides: [StageCorner: Task<Void, Never>] = [:]
        private var publication: Task<Void, Never>?
        private var trackingKey = false
        private(set) var visible: Set<StageCorner> = []

        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        override func updateTrackingAreas() {
            for area in areas { removeTrackingArea(area) }
            areas.removeAll()
            super.updateTrackingAreas()
            guard enabled, let window, window.isKeyWindow, bounds.width > 0, bounds.height > 0 else {
                reset()
                return
            }
            let options: NSTrackingArea.Options = [.mouseEnteredAndExited, .activeInKeyWindow, .enabledDuringMouseDrag]
            let cursor = convert(window.mouseLocationOutsideOfEventStream, from: nil)
            if !trackingKey { trackingKey = true; update(.lights, inside: true) }
            for corner in StageCorner.allCases {
                let rect = corner.zone(in: bounds)
                let area = NSTrackingArea(rect: rect, options: options, owner: self, userInfo: ["corner": corner.rawValue])
                addTrackingArea(area)
                areas.append(area)
                update(corner, inside: rect.contains(cursor))
            }
            showLights(visible.contains(.lights))
        }

        override func viewWillMove(toWindow newWindow: NSWindow?) {
            NotificationCenter.default.removeObserver(self)
            reset()
            super.viewWillMove(toWindow: newWindow)
        }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let window {
                for name in [NSWindow.didBecomeKeyNotification, NSWindow.didResignKeyNotification,
                             NSWindow.didEnterFullScreenNotification, NSWindow.didExitFullScreenNotification] {
                    NotificationCenter.default.addObserver(self, selector: #selector(windowChanged), name: name, object: window)
                }
            }
            updateTrackingAreas()
        }

        @objc private func windowChanged() { updateTrackingAreas() }

        func stop() {
            NotificationCenter.default.removeObserver(self)
            onVisibility = nil
            reset()
            publication?.cancel()
            publication = nil
        }

        private func reset() {
            trackingKey = false
            for task in hides.values { task.cancel() }
            hides.removeAll()
            setVisible([])
            showLights(true)
        }

        private func showLights(_ show: Bool) {
            let visible = show || window?.styleMask.contains(.fullScreen) == true
            for kind: NSWindow.ButtonType in [.closeButton, .miniaturizeButton, .zoomButton] {
                window?.standardWindowButton(kind)?.alphaValue = visible ? 1 : 0
            }
        }

        override func mouseEntered(with event: NSEvent) { handle(event, inside: true) }
        override func mouseExited(with event: NSEvent) { handle(event, inside: false) }

        private func handle(_ event: NSEvent, inside: Bool) {
            guard enabled, trackingKey, let area = event.trackingArea, areas.contains(where: { $0 === area }),
                  let key = area.userInfo?["corner"] as? String, let corner = StageCorner(rawValue: key) else { return }
            update(corner, inside: inside)
        }

        @discardableResult
        func update(_ corner: StageCorner, inside: Bool) -> Task<Void, Never>? {
            if inside {
                hides.removeValue(forKey: corner)?.cancel()
                setVisible(visible.union([corner]))
                return nil
            }
            guard visible.contains(corner), hides[corner] == nil else { return hides[corner] }
            let clock = ContinuousClock()
            let deadline = clock.now.advanced(by: delay)
            let task = Task { [weak self] in
                do { try await clock.sleep(until: deadline) } catch { return }
                guard let self, !Task.isCancelled else { return }
                hides[corner] = nil
                setVisible(visible.subtracting([corner]))
            }
            hides[corner] = task
            return task
        }

        private func setVisible(_ corners: Set<StageCorner>) {
            guard visible != corners else { return }
            visible = corners
            showLights(corners.contains(.lights))
            if publication == nil {
                publication = Task { [weak self] in
                    guard let self, !Task.isCancelled else { return }
                    publication = nil
                    onVisibility?(visible)
                }
            }
        }
    }
}
