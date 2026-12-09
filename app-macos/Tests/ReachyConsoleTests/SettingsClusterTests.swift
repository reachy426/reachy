import Foundation
import Testing

@testable import ReachyConsole

struct SettingsClusterTests {
    @Test func liveProviderShowsWorkspaceFieldsOnlyForBailian() throws {
        let items = try JSONDecoder().decode(SettingsCatalog.self, from: fixture("settings")).items
        let workspaceFields: Set<String> = ["QWEN_LIVE_REGION", "QWEN_LIVE_WORKSPACE_ID"]
        let platform = Set(SettingsSection.visibleItems(items, draft: [:]).map(\.env))
        let bailian = Set(SettingsSection.visibleItems(items, draft: ["QWEN_LIVE_PROVIDER": "bailian"]).map(\.env))
        #expect(platform.contains("QWEN_LIVE_PROVIDER") && platform.contains("DASHSCOPE_API_KEY"))
        #expect(workspaceFields.isDisjoint(with: platform))
        #expect(bailian.subtracting(platform) == workspaceFields)
    }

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
