import Foundation
import Testing

@testable import ReachyConsole

struct SettingsClusterTests {
    @Test func groupingRetainsEverySettingOnceAndKeepsCommonControlsFirst() throws {
        let catalog = try JSONDecoder().decode(SettingsCatalog.self, from: fixture("settings"))
        for (group, items) in Dictionary(grouping: catalog.items, by: \.group) {
            let clusters = SettingsCluster.partition(items, group: group)
            #expect(clusters.flatMap(\.items).map(\.env).sorted() == items.map(\.env).sorted())
            #expect(Set(clusters.map(\.id)).count == clusters.count)
            let foldedAreLast = clusters.drop(while: { !$0.folded }).allSatisfy { $0.folded }
            #expect(foldedAreLast)
        }
        let music = SettingsCluster.partition(catalog.items.filter { $0.group == "music" }, group: "music")
        #expect(music.first { $0.title == "播放与采集" }?.items.contains { $0.env == "MUSIC_AUDIO_SOURCE" } == true)
        #expect(music.first { $0.title == "律动动作" }?.items.contains { $0.env == "MUSIC_MOVE_PARTS" } == true)
    }
}
