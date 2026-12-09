import Foundation
import Testing
@testable import ReachyConsole

struct MusicStageBeatTests {
    @Test @MainActor func musicTextSkipsReplayAndClearsOnStop() {
        let model = AppModel(preferences: .init())
        let line = ["title": JSONValue.string("Song"), "line": .string("Current line")]
        model.apply(ServerEvent(seq: 1, t: 1, type: "music_lyrics", data: line, replay: true))
        #expect(model.musicText == MusicStageText())
        model.apply(ServerEvent(seq: 2, t: 2, type: "music_lyrics", data: line))
        #expect(model.musicText == MusicStageText(title: "Song", line: "Current line"))
        model.apply(ServerEvent(seq: 3, t: 3, type: "music_lyrics", data: ["title": .string("Next"), "line": .string("")]))
        #expect(model.musicText == MusicStageText(title: "Next"))
        #expect(model.logs.isEmpty)
        model.apply(ServerEvent(seq: 4, t: 4, type: "stage", data: ["stage": .string("session_stopped")]))
        #expect(model.musicText == MusicStageText())
    }

    @Test func titleAndLyricSettingsAreIndependentAndPersist() throws {
        let legacy = try JSONEncoder().encode(ConsolePreferences())
        var preferences = try JSONDecoder().decode(ConsolePreferences.self, from: legacy)
        #expect(preferences.musicTitle.visible && preferences.musicLyric.visible)
        preferences.musicTitle.visible = false
        preferences.musicTitle.fonts.han = "STSong"
        preferences.musicLyric.fonts.latin = "Menlo-Regular"
        preferences.musicLyric.size = 27
        let restored = try JSONDecoder().decode(ConsolePreferences.self, from: JSONEncoder().encode(preferences))
        #expect(restored.musicTitle == .init(size: 14, visible: false, fonts: .init(han: "STSong")))
        #expect(restored.musicLyric == .init(size: 27, fonts: .init(latin: "Menlo-Regular")))
    }

    @Test func crossWinkIsSampledOncePerLiveKick() {
        var state = MusicStageBeat()
        let time = Date.now.timeIntervalSince1970
        var draws: [MusicStageBeat.CrossWink] = []
        func apply(_ data: [String: JSONValue], choice: MusicStageBeat.CrossWink, replay: Bool = false) {
            state.apply(ServerEvent(seq: 1, t: time, type: "music_beat", data: data, replay: replay)) {
                draws.append(choice)
                return choice
            }
        }
        apply(["kick": .number(0.8)], choice: .right, replay: true)
        apply(["kick": .number(0.8)], choice: .left)
        apply(["accent": .number(0.8)], choice: .both)
        #expect(draws == [.left] && state.kick?.crossWink == .left)
        apply(["kick": .number(0.8)], choice: .right)
        #expect(state.kick?.crossWink == .right)
        apply(["kick": .number(0.8)], choice: .both)
        #expect(draws == [.left, .right, .both] && state.kick?.crossWink == .both)
    }

    @Test @MainActor func musicEventsDriveIndependentPulsesAndSkipReplay() throws {
        let model = AppModel(preferences: .init())
        let time = Date.now
        func event(_ seq: Int, _ data: [String: JSONValue], replay: Bool = false) -> ServerEvent {
            ServerEvent(seq: seq, t: time.timeIntervalSince1970, type: "music_beat", data: data, replay: replay)
        }
        model.apply(event(1, ["kick": .number(1)], replay: true))
        #expect(model.musicBeat.end == nil && model.musicBeat.kickIndex == nil)
        model.apply(event(2, ["kick": .number(0.64), "accent": .number(0)]))
        let kick = try #require(model.musicBeat.kick)
        #expect(model.musicBeat.accent == nil && model.musicBeat.kickIndex == 0)
        #expect(kick.energy(at: time) < 0.001)
        #expect(kick.energy(at: time.addingTimeInterval(0.04)) > 0.79)
        #expect(kick.energy(at: time.addingTimeInterval(0.22)) == 0)
        model.apply(event(3, ["accent": .number(1)]))
        let accent = try #require(model.musicBeat.accent)
        #expect(model.musicBeat.kick == kick && model.musicBeat.kickIndex == 0)
        #expect(accent.energy(at: time.addingTimeInterval(0.22)) > 0)
        #expect(accent.energy(at: time.addingTimeInterval(0.37)) == 0)
        model.apply(event(4, ["kick": .number(0.49)]))
        #expect(model.musicBeat.kickIndex == 1)
        #expect(model.logs.isEmpty)
        model.apply(event(5, ["reset": .bool(true)]))
        #expect(model.musicBeat.end == nil && model.musicBeat.kickIndex == nil)
    }
}
