import AppKit
import SwiftUI

@main
struct ReachyConsoleApp: App {
    @State private var model = AppModel()
    @State private var startupAt = Date.now
    @State private var launchFullScreen = CommandLine.arguments.contains("--fullscreen")
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        let locale = model.preferences.language.locale
        WindowGroup(locale.ui("Reachy 控制台")) {
            RootView(startupAt: startupAt, launchFullScreen: $launchFullScreen)
                .environment(model)
                .frame(minWidth: 880, minHeight: 640)
                .onAppear {
                    delegate.model = model
                    Task { await model.bootstrap() }
                }
        }
        .defaultSize(width: 1120, height: 760)
        .windowStyle(.hiddenTitleBar)
        .windowBackgroundDragBehavior(.enabled)
        .commands {
            ConsoleSettingsCommand(locale: locale)
            CommandGroup(replacing: .appTermination) {
                Button(locale.ui("退出 Reachy 控制台")) { NSApplication.shared.terminate(nil) }
                    .keyboardShortcut("q")
            }
            CommandMenu(locale.ui("机器人")) {
                Button(locale.ui("开始互动")) { Task { await model.startSession() } }
                    .keyboardShortcut("r", modifiers: [.command])
                Button(locale.ui("停止并归位")) { Task { await model.stopSession() } }
                    .keyboardShortcut("s", modifiers: [.command, .shift])
                Divider()
                Button(locale.ui("急停并归位")) { Task { await model.panic() } }
                    .keyboardShortcut(".", modifiers: [.command])
            }
        }
    }
}

private struct ConsoleSettingsCommand: Commands {
    let locale: Locale
    @FocusedValue(\.consoleSettings) private var showSettings
    @FocusedValue(\.consolePinned) private var pinned

    var body: some Commands {
        CommandGroup(replacing: .appSettings) {
            Button(locale.ui("设置…")) { showSettings?.wrappedValue.toggle() }
                .keyboardShortcut(",", modifiers: .command)
                .disabled(showSettings == nil)
        }
        CommandGroup(after: .windowArrangement) {
            Toggle(locale.ui("窗口置顶"), isOn: pinned ?? .constant(false))
                .keyboardShortcut("t", modifiers: [.command, .option])
                .disabled(pinned == nil)
        }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    var model: AppModel?

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let model, model.processRunning else { return .terminateNow }
        Task {
            await model.shutdown()
            NSApp.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }
}
