import AppKit
import SwiftUI

struct WindowBackdrop: NSViewRepresentable {
    func makeNSView(context: Context) -> BackdropSurface { BackdropSurface() }
    func updateNSView(_ view: BackdropSurface, context: Context) {}
    static func dismantleNSView(_ view: BackdropSurface, coordinator: ()) { view.stop() }
}

final class BackdropSurface: NSView {
    private let fallback = NativeGlass.Material(frame: .zero)
    private let imageSurface = NSView()
    private let capture = GlassCapture()
    private var tiles: [CGDirectDisplayID: CALayer] = [:]
    private var task: Task<Void, Never>?
    private var generation = 0

    override init(frame: CGRect) {
        super.init(frame: frame)
        wantsLayer = true
        fallback.autoresizingMask = [.width, .height]
        imageSurface.wantsLayer = true
        addSubview(fallback)
        addSubview(imageSurface)
    }

    required init?(coder: NSCoder) { nil }

    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    override func layout() {
        super.layout()
        fallback.frame = bounds
        imageSurface.frame = bounds
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        let center = NotificationCenter.default
        center.removeObserver(self)
        guard let window else { stop(); return }
        center.addObserver(self, selector: #selector(windowVisibilityChanged),
                           name: NSWindow.didChangeOcclusionStateNotification, object: window)
        center.addObserver(self, selector: #selector(windowVisibilityChanged),
                           name: NSWindow.didMiniaturizeNotification, object: window)
        center.addObserver(self, selector: #selector(windowVisibilityChanged),
                           name: NSWindow.didDeminiaturizeNotification, object: window)
        for name in [NSWindow.didMoveNotification, NSWindow.didResizeNotification, NSWindow.didChangeScreenNotification] {
            center.addObserver(self, selector: #selector(windowGeometryChanged), name: name, object: window)
        }
        startIfVisible()
    }

    func stop() {
        generation += 1
        task?.cancel()
        task = nil
        discardTiles()
        fallback.isHidden = false
    }

    private func discardTiles() {
        for layer in tiles.values { layer.removeFromSuperlayer() }
        tiles.removeAll()
    }

    @objc private func windowVisibilityChanged() {
        if visible { startIfVisible() }
        else { stop() }
    }

    @objc private func windowGeometryChanged() {
        if !tiles.isEmpty {
            discardTiles()
            fallback.isHidden = false
        }
    }

    private var visible: Bool {
        guard let window else { return false }
        return window.isVisible && !window.isMiniaturized && window.occlusionState.contains(.visible)
    }

    private func startIfVisible() {
        guard visible, task == nil else { return }
        let attempt = generation
        task = Task { [weak self] in
            // One in-flight frame, no capture queue; pause immediately when obscured.
            while !Task.isCancelled {
                let delay = await self?.sample(generation: attempt) ?? .seconds(1)
                do { try await Task.sleep(for: delay) } catch { return }
            }
        }
    }

    private func sample(generation attempt: Int) async -> Duration {
        guard visible else { return .milliseconds(180) }
        let targets = regions()
        guard !targets.isEmpty else { return .milliseconds(180) }
        do {
            var frames: [CGImage] = []
            for region in targets { frames.append(try await capture.render(region)) }
            guard !Task.isCancelled, attempt == generation, visible, targets == regions() else {
                return .milliseconds(16)
            }
            for id in Array(tiles.keys) where !targets.contains(where: { $0.displayID == id }) {
                tiles.removeValue(forKey: id)?.removeFromSuperlayer()
            }
            for (region, frame) in zip(targets, frames) {
                let layer = tiles[region.displayID] ?? CALayer()
                if layer.superlayer == nil {
                    layer.actions = ["contents": NSNull(), "bounds": NSNull(), "position": NSNull()]
                    layer.contentsGravity = .resize
                    imageSurface.layer?.addSublayer(layer)
                    tiles[region.displayID] = layer
                }
                layer.frame = region.destination
                layer.contents = frame
            }
            fallback.isHidden = true
            return .milliseconds(58)
        } catch {
            guard attempt == generation, !Task.isCancelled else { return .seconds(1) }
            discardTiles()
            fallback.isHidden = false
            return .seconds(1)
        }
    }

    private func regions() -> [GlassRegion] {
        guard let window else { return [] }
        let surface = window.convertToScreen(convert(bounds, to: nil))
        return NSScreen.screens.compactMap { screen in
            guard let number = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber else { return nil }
            return GlassRegion(windowSurface: surface, display: screen.frame, displayID: number.uint32Value)
        }
    }
}
