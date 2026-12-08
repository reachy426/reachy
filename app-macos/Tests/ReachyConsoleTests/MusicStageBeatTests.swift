import Foundation
import Testing
@testable import ReachyConsole

struct MusicStageBeatTests {
    @Test @MainActor func lyricDisplaySkipsReplayAndClearsOnStop() {
        let model = AppModel(preferences: .init())
        let line = ["line": JSONValue.string("Current line")]
        model.apply(ServerEvent(seq: 1, t: 1, type: "music_lyrics", data: line, replay: true))
        #expect(model.musicLyric == nil)
        model.apply(ServerEvent(seq: 2, t: 2, type: "music_lyrics", data: line))
        #expect(model.musicLyric == "Current line")
        #expect(model.logs.isEmpty)
        model.apply(ServerEvent(seq: 3, t: 3, type: "stage", data: ["stage": .string("session_stopped")]))
        #expect(model.musicLyric == nil)
    }

    @Test @MainActor func musicEventsDriveIndependentPulsesAndSkipReplay() throws {
        let model = AppModel(preferences: .init())
        let time = Date.now
        func event(_ seq: Int, _ data: [String: JSONValue], replay: Bool = false) -> ServerEvent {
            ServerEvent(seq: seq, t: time.timeIntervalSince1970, type: "music_beat", data: data, replay: replay)
        }
        model.apply(event(1, ["kick": .number(1)], replay: true))
        #expect(model.musicBeat.end == nil)
        model.apply(event(2, ["kick": .number(0.64), "accent": .number(0)]))
        let kick = try #require(model.musicBeat.kick)
        #expect(model.musicBeat.accent == nil)
        #expect(kick.energy(at: time) < 0.001)
        #expect(kick.energy(at: time.addingTimeInterval(0.04)) > 0.79)
        #expect(kick.energy(at: time.addingTimeInterval(0.22)) == 0)
        model.apply(event(3, ["accent": .number(1)]))
        let accent = try #require(model.musicBeat.accent)
        #expect(model.musicBeat.kick == kick)
        #expect(accent.energy(at: time.addingTimeInterval(0.22)) > 0)
        #expect(accent.energy(at: time.addingTimeInterval(0.37)) == 0)
        #expect(model.logs.isEmpty)
        model.apply(event(4, ["reset": .bool(true)]))
        #expect(model.musicBeat.end == nil)
    }
}
