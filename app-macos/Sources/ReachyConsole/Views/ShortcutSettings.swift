import AppKit
import SwiftUI

struct ShortcutSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale
    @Environment(\.appearsActive) private var appearsActive
    @FocusState private var focusedAction: ConsoleShortcut?
    @State private var recording: ConsoleShortcut?
    @State private var monitor: Any?
    @State private var message: String?

    var body: some View {
        ScrollView {
            Card(title: locale.ui("应用内快捷键"), subtitle: locale.ui("点按当前快捷键即可更改，保存后立即生效。")) {
                Grid(alignment: .leading, horizontalSpacing: 24, verticalSpacing: 10) {
                    GridRow {
                        heading("操作").frame(maxWidth: .infinity, alignment: .leading)
                        heading("当前")
                        heading("默认")
                    }
                    ForEach(ConsoleShortcut.allCases) { action in
                        GridRow {
                            Text(locale.ui(action.rawValue)).consoleFont(14)
                            chordButton(action)
                            chordLabel(action.defaultChord.display).foregroundStyle(ConsolePalette.muted)
                        }
                    }
                    GridRow {
                        Text(locale.ui("返回对话舞台")).consoleFont(14)
                        chordLabel("Esc")
                        chordLabel("Esc").foregroundStyle(ConsolePalette.muted)
                    }
                }
                Text(message ?? locale.ui(recording == nil ? "Esc 固定用于退出设置或文字输入。" : "按下包含 ⌘ 或 ⌃ 的组合键；Esc 取消录入。"))
                    .consoleFont(13)
                    .foregroundStyle(message == nil ? ConsolePalette.muted : .orange)
                    .accessibilityAddTraits(.updatesFrequently)
                Button(locale.ui("恢复默认快捷键")) {
                    stopRecording()
                    model.shortcuts = .init()
                }
                .disabled(model.shortcuts.isDefault)
            }
            .padding(.horizontal, 16)
        }
        .onDisappear(perform: stopRecording)
        .onChange(of: appearsActive) { _, active in if !active { stopRecording() } }
    }

    private func heading(_ key: String) -> some View {
        Text(locale.ui(key)).consoleFont(12, medium: true).foregroundStyle(ConsolePalette.muted)
    }

    private func chordLabel(_ value: String, underlined: Bool = false) -> some View {
        Text(verbatim: value).underline(underlined).font(.system(.body, design: .monospaced))
    }

    private func chordButton(_ action: ConsoleShortcut) -> some View {
        let active = recording == action
        let value = model.shortcuts[action].display
        return Button {
            if active { stopRecording() } else { startRecording(action) }
        } label: {
            chordLabel(active ? locale.ui("等待按键…") : value, underlined: focusedAction == action)
        }
        .buttonStyle(.bordered)
        .focused($focusedAction, equals: action)
        .accessibilityLabel("\(locale.ui(action.rawValue)) · \(active ? locale.ui("等待按键…") : value)")
    }

    private func startRecording(_ action: ConsoleShortcut) {
        stopRecording()
        guard let window = NSApp.keyWindow else { return }
        recording = action
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak window] event in
            guard let window, event.window === window else { return event }
            if !event.isARepeat { record(event, for: action) }
            return nil
        }
    }

    private func record(_ event: NSEvent, for action: ConsoleShortcut) {
        if event.keyCode == 53 && event.modifierFlags.isDisjoint(with: ShortcutChord.modifierMask) {
            stopRecording()
            return
        }
        guard let chord = ShortcutChord(event: event) else {
            message = locale.ui("请用 ⌘ 或 ⌃ 搭配字母、数字或标点。")
            return
        }
        if chord != model.shortcuts[action] {
            if let conflict = model.shortcuts.conflict(for: chord, except: action) {
                message = locale.message("快捷键已用于：\(locale.ui(conflict.rawValue))")
                return
            }
            if let menu = NSApp.mainMenu, chord.isUsed(in: menu) {
                message = locale.ui("该快捷键已被菜单占用。")
                return
            }
            model.shortcuts.assign(chord, to: action)
        }
        stopRecording()
    }

    private func stopRecording() {
        if let monitor { NSEvent.removeMonitor(monitor) }
        monitor = nil
        recording = nil
        message = nil
    }
}
