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
            ConsoleSettingsCommand(locale: locale, shortcuts: model.shortcuts)
            CommandGroup(replacing: .appTermination) {
                Button(locale.ui(ConsoleShortcut.quit.rawValue)) { NSApplication.shared.terminate(nil) }
                    .keyboardShortcut(model.shortcuts[.quit].keyboardShortcut)
            }
            CommandMenu(locale.ui("机器人")) {
                Button(locale.ui(ConsoleShortcut.start.rawValue)) { Task { await model.startSession() } }
                    .keyboardShortcut(model.shortcuts[.start].keyboardShortcut)
                Button(locale.ui(ConsoleShortcut.stop.rawValue)) { Task { await model.stopSession() } }
                    .keyboardShortcut(model.shortcuts[.stop].keyboardShortcut)
                Toggle(locale.ui(ConsoleShortcut.mute.rawValue), isOn: Binding(
                    get: { model.session.muted == true },
                    set: { muted in Task { await model.setOutputMuted(muted) } }))
                    .keyboardShortcut(model.shortcuts[.mute].keyboardShortcut)
                    .disabled(model.client == nil || model.mutePending)
                Divider()
                Button(locale.ui(ConsoleShortcut.panic.rawValue)) { Task { await model.panic() } }
                    .keyboardShortcut(model.shortcuts[.panic].keyboardShortcut)
            }
        }
    }
}

private struct ConsoleSettingsCommand: Commands {
    let locale: Locale
    let shortcuts: ConsoleShortcuts
    @FocusedValue(\.consoleSettings) private var showSettings
    @FocusedValue(\.consolePinned) private var pinned
    @FocusedValue(\.consoleInput) private var inputMode

    var body: some Commands {
        CommandGroup(replacing: .appSettings) {
            Button(locale.ui("设置…")) { showSettings?.wrappedValue.toggle() }
                .keyboardShortcut(shortcuts[.settings].keyboardShortcut)
                .disabled(showSettings == nil)
        }
        CommandGroup(after: .windowArrangement) {
            Toggle(locale.ui(ConsoleShortcut.pin.rawValue), isOn: pinned ?? .constant(false))
                .keyboardShortcut(shortcuts[.pin].keyboardShortcut)
                .disabled(pinned == nil)
            Button(locale.ui(ConsoleShortcut.fullScreen.rawValue)) { NSApp.keyWindow?.toggleFullScreen(nil) }
                .keyboardShortcut(shortcuts[.fullScreen].keyboardShortcut)
                .disabled(showSettings == nil)
            Toggle(locale.ui(ConsoleShortcut.textInput.rawValue), isOn: inputMode ?? .constant(false))
                .keyboardShortcut(shortcuts[.textInput].keyboardShortcut)
                .disabled(inputMode == nil)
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
