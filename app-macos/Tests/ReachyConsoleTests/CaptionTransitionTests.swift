import AppKit
import SwiftUI
import Testing

@testable import ReachyConsole

@MainActor @Observable
private final class CaptionCueTrace {
    var key: Int?
    @ObservationIgnored var progress: [Double] = []
}

private struct CaptionTraceText: View {
    @Environment(\.captionProgress) private var frame
    let trace: CaptionCueTrace

    var body: some View {
        Text("Reachy 你好").onChange(of: frame.amount, initial: true) { _, value in
            trace.progress.append(value)
        }
    }
}

private struct CaptionTraceStage: View {
    let trace: CaptionCueTrace

    var body: some View {
        CaptionSlot(cue: trace.key.map {
            CaptionCue(text: "Reachy \($0)", speaker: .robot, motion: .init(enter: .stagger, exit: .dissolve), look: .init())
        }) { _ in CaptionTraceText(trace: trace) }
        .frame(width: 280, height: 60)
    }
}

struct CaptionTransitionTests {
    @Test @MainActor func liveSlotAnimatesArrivalReplacementAndRemoval() async throws {
        let trace = CaptionCueTrace()
        let window = NSWindow(contentRect: CGRect(x: 8, y: 8, width: 280, height: 60), styleMask: [.borderless],
                              backing: .buffered, defer: false)
        window.alphaValue = 0.05
        window.contentView = NSHostingView(rootView: CaptionTraceStage(trace: trace))
        window.orderFrontRegardless()
        defer { window.orderOut(nil) }
        try await Task.sleep(for: .milliseconds(85))
        for key in [1, 2, nil] as [Int?] {
            trace.progress = []
            trace.key = key
            try await Task.sleep(for: .milliseconds(375))
            let interpolated = trace.progress.contains { (0.03..<0.97).contains($0) }
            #expect(interpolated, Comment(rawValue: "Cue \(String(describing: key)): \(trace.progress)"))
        }
    }
}
