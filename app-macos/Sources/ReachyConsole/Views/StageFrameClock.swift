import AppKit
import Observation
import SwiftUI

@MainActor @Observable
final class StageFrameClock {
    var date = Date.now
}

extension EnvironmentValues {
    @Entry var stageClock: StageFrameClock? = nil
}

/// One clock for the stage's animated layers, tied to the window's display.
struct StageFrameDriver: NSViewRepresentable {
    let clock: StageFrameClock
    let active: Bool

    func makeNSView(context: Context) -> Driver { Driver() }
    func updateNSView(_ view: Driver, context: Context) {
        view.clock = clock
        view.active = active
        view.updateLink()
    }
    static func dismantleNSView(_ view: Driver, coordinator: ()) { view.stop() }

    final class Driver: NSView {
        weak var clock: StageFrameClock?
        var active = false
        private var link: CADisplayLink?

        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            NotificationCenter.default.removeObserver(self)
            stop()
            if let window {
                for name in [NSWindow.didChangeScreenNotification, NSWindow.didChangeOcclusionStateNotification] {
                    NotificationCenter.default.addObserver(self, selector: #selector(screenChanged), name: name, object: window)
                }
            }
            updateLink()
        }

        @objc private func screenChanged() { stop(); updateLink() }

        func updateLink() {
            guard active, let window, let screen = window.screen, window.occlusionState.contains(.visible) else {
                stop()
                return
            }
            guard link == nil else { return }
            let display = screen.displayLink(target: self, selector: #selector(tick(_:)))
            let maximum = Float(screen.maximumFramesPerSecond)
            if maximum >= 30 {
                // 舞台是整屏渐变 + 光晕，120Hz 只是把同一帧重绘两次；
                // 60Hz 视觉无差，WindowServer 负担直接减半。
                let preferred = min(60, maximum)
                display.preferredFrameRateRange = CAFrameRateRange(
                    minimum: min(30, preferred), maximum: preferred, preferred: preferred)
            }
            display.add(to: .main, forMode: .common)
            link = display
        }

        func stop() { link?.invalidate(); link = nil }

        @objc private func tick(_ link: CADisplayLink) {
            clock?.date = Date.now.addingTimeInterval(max(0, link.targetTimestamp - CACurrentMediaTime()))
        }
    }
}

struct StageFrames<Content: View>: View {
    @Environment(\.stageClock) private var clock
    let interval: TimeInterval
    let paused: Bool
    @ViewBuilder let content: (Date) -> Content

    var body: some View {
        if let clock {
            content(paused ? .now : clock.date)
        } else {
            TimelineView(.animation(minimumInterval: interval, paused: paused)) { tick in content(tick.date) }
        }
    }
}
