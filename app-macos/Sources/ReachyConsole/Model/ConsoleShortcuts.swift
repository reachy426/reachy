import AppKit
import SwiftUI

enum ConsoleShortcut: String, CaseIterable, Codable, Identifiable {
    case settings = "展开设置"
    case pin = "窗口置顶"
    case fullScreen = "切换全屏"
    case textInput = "文字输入模式"
    case mute = "静音模式"
    case start = "开始互动"
    case stop = "停止并归位"
    case panic = "急停并归位"
    case quit = "退出 Reachy 控制台"

    var id: Self { self }

    var defaultChord: ShortcutChord {
        switch self {
        case .settings: ShortcutChord(",")
        case .pin: ShortcutChord("t", [.command, .option])
        case .fullScreen: ShortcutChord("f", [.command, .shift])
        case .textInput: ShortcutChord("i", [.command, .shift])
        case .mute: ShortcutChord("u", [.command, .shift])
        case .start: ShortcutChord("r")
        case .stop: ShortcutChord("s", [.command, .shift])
        case .panic: ShortcutChord(".")
        case .quit: ShortcutChord("q")
        }
    }
}

struct ShortcutChord: Codable, Equatable {
    static let modifierMask: NSEvent.ModifierFlags = [.control, .option, .shift, .command]
    private let key: String
    private let modifierBits: UInt

    init(_ key: String, _ modifiers: NSEvent.ModifierFlags = .command) {
        self.key = key
        modifierBits = modifiers.rawValue
    }

    init?(event: NSEvent) {
        let flags = event.modifierFlags.intersection(Self.modifierMask)
        guard !flags.isDisjoint(with: [.command, .control]),
              let key = event.characters(byApplyingModifiers: [])?.lowercased(),
              key.utf8.count == 1, let byte = key.utf8.first, (33...126).contains(byte) else { return nil }
        self.init(key, flags)
    }

    private var flags: NSEvent.ModifierFlags { .init(rawValue: modifierBits) }

    var display: String {
        (flags.contains(.control) ? "⌃" : "") + (flags.contains(.option) ? "⌥" : "")
            + (flags.contains(.shift) ? "⇧" : "") + (flags.contains(.command) ? "⌘" : "") + key.uppercased()
    }

    var keyboardShortcut: KeyboardShortcut {
        var modifiers: EventModifiers = []
        if flags.contains(.control) { modifiers.insert(.control) }
        if flags.contains(.option) { modifiers.insert(.option) }
        if flags.contains(.shift) { modifiers.insert(.shift) }
        if flags.contains(.command) { modifiers.insert(.command) }
        return KeyboardShortcut(KeyEquivalent(Character(key)), modifiers: modifiers)
    }

    func isUsed(in menu: NSMenu) -> Bool {
        menu.items.contains { item in
            if let submenu = item.submenu { return isUsed(in: submenu) }
            let equivalent = item.keyEquivalent
            var modifiers = item.keyEquivalentModifierMask.intersection(Self.modifierMask)
            if equivalent != equivalent.lowercased() { modifiers.insert(.shift) }
            return key == equivalent.lowercased() && flags == modifiers
        }
    }
}

struct ConsoleShortcuts: Codable {
    private static let storageKey = "consoleShortcuts"
    private var overrides: [ConsoleShortcut: ShortcutChord] = [:]

    var isDefault: Bool { overrides.isEmpty }

    subscript(action: ConsoleShortcut) -> ShortcutChord {
        overrides[action] ?? action.defaultChord
    }

    func conflict(for chord: ShortcutChord, except action: ConsoleShortcut) -> ConsoleShortcut? {
        ConsoleShortcut.allCases.first { $0 != action && self[$0] == chord }
    }

    mutating func assign(_ chord: ShortcutChord, to action: ConsoleShortcut) {
        overrides[action] = chord == action.defaultChord ? nil : chord
    }

    static func load(_ defaults: UserDefaults = .standard) -> Self {
        guard let data = defaults.data(forKey: storageKey),
              var shortcuts = try? JSONDecoder().decode(Self.self, from: data) else { return .init() }
        // Keep older custom shortcuts if they already use a new default.
        for action in [ConsoleShortcut.fullScreen, .textInput, .mute] where shortcuts.overrides[action] == nil {
            guard shortcuts.conflict(for: action.defaultChord, except: action) != nil else { continue }
            let free = "abcdefghijklmnopqrstuvwxyz".lazy.map { ShortcutChord(String($0), [.control, .shift, .command]) }
                .first { shortcuts.conflict(for: $0, except: action) == nil }
            if let free { shortcuts.assign(free, to: action) }
        }
        return shortcuts
    }

    func save(_ defaults: UserDefaults = .standard) {
        if isDefault {
            defaults.removeObject(forKey: Self.storageKey)
        } else if let data = try? JSONEncoder().encode(self) {
            defaults.set(data, forKey: Self.storageKey)
        }
    }
}
