import AppKit
import SwiftUI

struct ConsoleGlass: View {
    let reduceTransparency: Bool
    var fullScreen = false
    @Environment(\.stageAppearance) private var appearance
    @State private var authorized = CGPreflightScreenCaptureAccess()

    var body: some View {
        let optics = GlassOptics(amount: appearance.windowBlur, reduceTransparency: reduceTransparency)
        ZStack {
            switch optics.backdrop(fullScreen: fullScreen, live: appearance.capture, authorized: authorized) {
            case .live: WindowBackdrop()
            case .system: NativeGlass()
            case .none: EmptyView()
            }
            Color(hex: appearance.windowTint)
                .overlay {
                    if fullScreen && !reduceTransparency {
                        LinearGradient(colors: [.white.opacity(0.05), .clear, .black.opacity(0.16)],
                                       startPoint: .top, endPoint: .bottom)
                    }
                }
                .compositingGroup()
                .opacity(fullScreen ? 1 : optics.paperOpacity)
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            authorized = CGPreflightScreenCaptureAccess()
        }
        .onChange(of: appearance.capture) { _, enabled in
            if enabled { authorized = CGPreflightScreenCaptureAccess() }
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}
