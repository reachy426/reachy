import AppKit
import SwiftUI

@main
struct ReachyConsoleApp: App {
    @State private var model = AppModel()
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        WindowGroup("Reachy 控制台") {
            RootView()
                .environment(model)
                .frame(minWidth: 880, minHeight: 640)
                .task {
                    delegate.model = model
                    await model.bootstrap()
                }
        }
        .defaultSize(width: 1120, height: 760)
        .windowToolbarStyle(.unified)
        .commands {
            CommandGroup(replacing: .appTermination) {
                Button("退出 Reachy 控制台") { NSApplication.shared.terminate(nil) }
                    .keyboardShortcut("q")
            }
            CommandMenu("机器人") {
                Button("开始互动") { Task { await model.startSession() } }
                    .keyboardShortcut("r", modifiers: [.command])
                Button("停止并归位") { Task { await model.stopSession() } }
                    .keyboardShortcut("s", modifiers: [.command, .shift])
                Divider()
                Button("急停并归位") { Task { await model.panic() } }
                    .keyboardShortcut(".", modifiers: [.command])
            }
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
