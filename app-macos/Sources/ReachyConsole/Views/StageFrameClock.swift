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
    let maxRefresh: Bool

    func makeNSView(context: Context) -> Driver { Driver() }
    func updateNSView(_ view: Driver, context: Context) {
        view.clock = clock
        view.active = active
        view.maxRefresh = maxRefresh
        view.updateLink()
    }
    static func dismantleNSView(_ view: Driver, coordinator: ()) { view.stop() }

    final class Driver: NSView {
        weak var clock: StageFrameClock?
        var active = false
        var maxRefresh = false
        private var link: CADisplayLink?
        private var lastRateRequest = ""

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
            guard active, let window, let screen = window.screen,
                  window.occlusionState.contains(.visible) else {
                stop()
                return
            }
            let maximum = Float(screen.maximumFramesPerSecond)
            let range = Self.frameRate(maximum: maximum, fullScreen: maxRefresh)
            let preferred = range.preferred ?? range.maximum
            let target = preferred > 0 ? "\(Int(preferred))Hz" : "system"
            let request = "requested=\(target) fullScreen=\(maxRefresh)"
            if request != lastRateRequest {
                lastRateRequest = request
                UserDefaults.standard.set(request, forKey: "lastStageRate")
            }
            if let link {
                if link.preferredFrameRateRange != range { link.preferredFrameRateRange = range }
                return
            }
            let display = screen.displayLink(target: self, selector: #selector(tick(_:)))
            display.preferredFrameRateRange = range
            display.add(to: .main, forMode: .common)
            link = display
        }

        func stop() { link?.invalidate(); link = nil }

        @objc private func tick(_ link: CADisplayLink) {
            clock?.date = Date.now.addingTimeInterval(max(0, link.targetTimestamp - CACurrentMediaTime()))
        }
    }
}

extension StageFrameDriver.Driver {
    /// Requests the panel maximum in fullscreen and caps the windowed request at 60 Hz.
    nonisolated static func frameRate(maximum: Float,
                                     fullScreen: Bool) -> CAFrameRateRange {
        guard maximum >= 30 else { return CAFrameRateRange.default }
        let preferred = fullScreen ? maximum : min(60, maximum)
        let floor = fullScreen ? min(60, preferred) : min(30, preferred)
        return CAFrameRateRange(minimum: floor, maximum: preferred, preferred: preferred)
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
