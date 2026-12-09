import AppKit
import Testing

@testable import ReachyConsole

@Suite("Keyboard shortcuts")
@MainActor
struct ShortcutSettingsTests {
    @Test func remappingPinPersistsAndResetRestoresDefaults() throws {
        let suite = "reachy.shortcuts.\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        var shortcuts = ConsoleShortcuts.load(defaults)
        #expect(shortcuts[.settings].display == "⌘,")
        #expect(shortcuts[.pin].display == "⌥⌘T")
        let chord = ShortcutChord("j", [.command, .shift])
        shortcuts.assign(chord, to: .pin)
        shortcuts.save(defaults)
        let reloaded = ConsoleShortcuts.load(defaults)
        #expect(reloaded[.pin] == chord)
        #expect(reloaded[.settings].display == "⌘,")
        #expect(reloaded.conflict(for: chord, except: .settings) == .pin)
        #expect(reloaded.conflict(for: chord, except: .pin) == nil)
        ConsoleShortcuts().save(defaults)
        #expect(ConsoleShortcuts.load(defaults)[.pin].display == "⌥⌘T")
    }

    @Test func stageShortcutsDefaultAndPreserveOlderCustomChords() throws {
        let suite = "reachy.shortcuts.\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        var shortcuts = ConsoleShortcuts()
        #expect(shortcuts[.fullScreen].display == "⇧⌘F")
        #expect(shortcuts[.textInput].display == "⇧⌘I")
        #expect(shortcuts[.mute].display == "⇧⌘U")
        let previouslyAssigned = shortcuts[.textInput]
        shortcuts.assign(previouslyAssigned, to: .pin)
        shortcuts.save(defaults)
        let loaded = ConsoleShortcuts.load(defaults)
        #expect(loaded[.pin] == previouslyAssigned)
        #expect(loaded[.textInput] != previouslyAssigned)
        #expect(loaded.conflict(for: loaded[.textInput], except: .textInput) == nil)
    }

    @Test func detectsNativeMenuConflictsInSubmenus() {
        let root = NSMenu(), submenu = NSMenu()
        let parent = root.addItem(withTitle: "Edit", action: nil, keyEquivalent: "")
        parent.submenu = submenu
        submenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        #expect(ShortcutChord("c").isUsed(in: root))
        #expect(!ShortcutChord("c", [.command, .shift]).isUsed(in: root))
    }
}
