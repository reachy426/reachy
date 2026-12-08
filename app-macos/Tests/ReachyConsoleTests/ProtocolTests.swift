import Foundation
import Testing

@testable import ReachyConsole

/// 协议样例由 pytest（tests/test_bridge_fixtures.py）生成，两端字段必须一致。
func fixture(_ name: String) throws -> Data {
    let url = Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures")
        ?? Bundle.module.url(forResource: name, withExtension: "json")
    return try Data(contentsOf: #require(url))
}

@Suite("协议解码")
struct FixtureTests {
    @Test("state 快照包含阶段、限幅与会话")
    func decodeState() throws {
        let state = try JSONDecoder().decode(BridgeState.self, from: fixture("state"))
        #expect(!state.version.isEmpty)
        #expect(state.stage == "connected")
        #expect(state.limits.pitch > 0)
        #expect(state.daemon.port > 0)
        #expect(state.session != nil)
        #expect(state.isConnected)
    }

    @Test("设置清单覆盖关键项与重启语义")
    func decodeSettings() throws {
        let catalog = try JSONDecoder().decode(SettingsCatalog.self, from: fixture("settings"))
        let byEnv = Dictionary(uniqueKeysWithValues: catalog.items.map { ($0.env, $0) })
        #expect(byEnv["LLM_MODE"]?.type == "choice")
        #expect(byEnv["DEEPSEEK_API_KEY"]?.secret == true)
        #expect(byEnv["VISION_FPS"]?.value.double != nil)
        let speaker = try #require(byEnv["TTS_SPEAKER"])
        #expect(speaker.group == "voice" && speaker.restart == "tts")
        #expect(speaker.type == "choice" && speaker.choices?.contains("Vivian") == true)
        #expect(catalog.restarts.contains("hot"))
    }

    @Test("库目录含表情、舞蹈、声线与曲风")
    func decodeLibrary() throws {
        let library = try JSONDecoder().decode(Library.self, from: fixture("library"))
        #expect(library.emotions.count > 10)
        #expect(!library.dances.isEmpty)
        #expect(library.fx["eve_cute"] != nil)
        #expect(library.music.count >= 12)
        #expect(library.walle.contains("curious"))
    }

    @Test("实验清单与事件流可解码且 seq 单调")
    func decodeLabsAndEvents() throws {
        let labs = try JSONDecoder().decode(LabList.self, from: fixture("labs"))
        #expect(labs.labs.contains { $0.id == "vad" })
        let page = try JSONDecoder().decode(LogsPage.self, from: fixture("events"))
        #expect(!page.events.isEmpty)
        let seqs = page.events.map(\.seq)
        #expect(seqs == seqs.sorted())
        #expect(page.events.contains { $0.type == "stage" })
    }

    @Test("错误体带 code/message")
    func decodeError() throws {
        let error = try JSONDecoder().decode(BridgeError.self, from: fixture("error"))
        #expect(!error.message.isEmpty)
    }
}

@Suite("JSONValue")
struct JSONValueTests {
    @Test("字符串/数字/布尔互转")
    func accessors() {
        #expect(JSONValue.string("0.55").double == 0.55)
        #expect(JSONValue.number(1).bool == true)
        #expect(JSONValue.bool(false).string == "0")
        #expect(JSONValue.array([.string("head"), .string("body")]).items?.count == 2)
        #expect(JSONValue.object(["a": .number(1)]).fields?["a"]?.double == 1)
    }

    @Test("编码保持数值形态")
    func encoding() throws {
        let data = try JSONEncoder().encode(["n": JSONValue.number(3)])
        #expect(String(data: data, encoding: .utf8) == "{\"n\":3}")
    }
}

@Suite("事件归约")
struct EventTests {
    @Test("stage 事件推进阶段并记录轨迹")
    @MainActor
    func stageEvent() async throws {
        let model = AppModel()
        model.apply(ServerEvent(seq: 1, t: 0, type: "stage",
                                data: ["stage": .string("daemon_ready")]))
        #expect(model.stage == "daemon_ready")
        #expect(model.stageTrail == ["daemon_ready"])
    }

    @Test("转写与日志都进缓冲区")
    @MainActor
    func transcriptEvent() async throws {
        let model = AppModel()
        model.apply(ServerEvent(seq: 2, t: 0, type: "transcript",
                                data: ["role": .string("user"), "text": .string("你好")]))
        #expect(model.transcript.count == 1)
        #expect(model.transcript[0].text == "你好")
        model.apply(ServerEvent(seq: 3, t: 0, type: "log",
                                data: ["level": .string("error"), "line": .string("失败了")]))
        #expect(model.filteredLogs(level: "error", query: "").count == 1)
        #expect(model.filteredLogs(level: "all", query: "失败").count == 1)
    }

    @Test @MainActor func tapStatusSurvivesMusicUpdatesAndClearsOnStop() {
        let model = AppModel()
        model.apply(ServerEvent(seq: 1, t: 0, type: "music", data: ["event": .string("tap"), "status": .string("silent")]))
        model.apply(ServerEvent(seq: 2, t: 0, type: "music", data: ["event": .string("status"), "line": .string("~95 BPM")]))
        #expect(model.tapStatus == .silent)
        #expect(model.musicLine == "~95 BPM")
        model.apply(ServerEvent(seq: 3, t: 0, type: "stage", data: ["stage": .string("session_stopped")]))
        #expect(model.tapStatus == nil)
    }

    @Test("重复 seq 被忽略")
    @MainActor
    func dedupe() async throws {
        let model = AppModel()
        model.apply(ServerEvent(seq: 5, t: 0, type: "log", data: ["line": .string("a")]))
        model.apply(ServerEvent(seq: 5, t: 0, type: "log", data: ["line": .string("b")]))
        #expect(model.logs.count == 1)
    }

    @Test("遥测不刷日志但更新会话")
    @MainActor
    func telemetry() async throws {
        let model = AppModel()
        model.apply(ServerEvent(seq: 6, t: 0, type: "telemetry",
                                data: ["state": .string("SPEAKING"), "rms": .number(0.2),
                                       "active": .bool(true), "music": .bool(true),
                                       "moveParts": .array([.string("antennas")])]))
        #expect(model.logs.isEmpty)
        #expect(model.session.state == "SPEAKING")
        #expect(model.session.music)
        #expect(model.session.rms == 0.2)
    }
}
