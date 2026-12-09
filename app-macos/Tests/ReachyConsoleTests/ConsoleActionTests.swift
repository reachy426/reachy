import Foundation
import Security
import Testing

@testable import ReachyConsole

@Suite
@MainActor
struct ConsoleActionTests {
    @Test func rejectedActionsDoNotReportSuccessOrRememberThePreset() async {
        let model = AppModel()
        model.client = client(action: #"{"ok":false}"#)
        let originalFX = model.fxPreset

        let played = await model.play(kind: "walle", name: "happy")
        #expect(!played)
        #expect(model.errorText.contains("未能播放"))

        await model.setFX("test_fx")
        #expect(model.fxPreset == originalFX)
        #expect(model.errorText.contains("未能切换声线"))

        await model.say("test preview")
        #expect(model.errorText.contains("未能试听"))
    }

    @Test(arguments: [#"{"ok":"true"}"#, #"{}"#])
    func malformedAcknowledgmentDoesNotCountAsAcceptance(_ body: String) async {
        let model = AppModel()
        model.client = client(action: body)
        let played = await model.play(kind: "walle", name: "happy")
        #expect(!played)
        #expect(!model.errorText.isEmpty)
    }

    @Test func motorActionsRequireRealConnectionButSoundActionsStillWork() async {
        let model = AppModel()
        model.client = client(action: #"{"ok":true,"name":"happy"}"#)
        model.session.active = true
        let playedDance = await model.play(kind: "dance", name: "example")
        #expect(!playedDance)
        let playedSound = await model.play(kind: "walle", name: "happy")
        #expect(playedSound)
    }

    @Test func stageTextAndMuteUseDedicatedActions() async throws {
        let model = AppModel()
        let wire = try fixture("state")
        var snapshot = try #require(JSONSerialization.jsonObject(with: wire) as? [String: Any])
        var session = try #require(snapshot["session"] as? [String: Any])
        session["muted"] = true
        snapshot["session"] = session
        let mutedState = try JSONSerialization.data(withJSONObject: snapshot)
        let base = try #require(URL(string: "http://127.0.0.1:1/"))
        model.client = BridgeClient(base: base, token: "test") { request in
            let url = try #require(request.url)
            let response = try #require(HTTPURLResponse(url: url, statusCode: 200, httpVersion: nil, headerFields: nil))
            if url.path == "/api/state" { return (mutedState, response) }
            let body = try #require(request.httpBody)
            let payload = try #require(JSONSerialization.jsonObject(with: body) as? [String: Any])
            switch url.path {
            case "/api/actions/chat": #expect(payload["text"] as? String == "你好")
            case "/api/actions/mute": #expect(payload["muted"] as? Bool == true)
            default: Issue.record("Unexpected endpoint: \(url.path)")
            }
            return (Data(#"{"ok":true}"#.utf8), response)
        }
        #expect(await model.sendStageText("你好"))
        await model.setOutputMuted(true)
        #expect(model.session.muted == true)
        #expect(!model.mutePending)
        model.client = client(action: #"{"ok":false}"#)
        #expect(!(await model.sendStageText("重试")))
    }

    @Test func stateDecodesQueuedAudioForStopControl() throws {
        let wire = try fixture("state")
        var snapshot = try #require(JSONSerialization.jsonObject(with: wire) as? [String: Any])
        let model = AppModel()
        snapshot.removeValue(forKey: "audioWaiting")
        model.state = try JSONDecoder().decode(BridgeState.self, from: JSONSerialization.data(withJSONObject: snapshot))
        #expect(!model.audioWaiting)

        snapshot["audioWaiting"] = true
        model.state = try JSONDecoder().decode(BridgeState.self, from: JSONSerialization.data(withJSONObject: snapshot))
        #expect(model.audioWaiting)
    }

    @Test func keychainUpdateFailureLeavesExistingRecordIntact() {
        var stored: Data? = Data("original".utf8)
        let status = Keychain.save("replacement", for: "test", update: { _, _ in
            errSecInteractionNotAllowed
        }, add: { _ in
            Issue.record("A failed update must not try to create another record")
            return errSecDuplicateItem
        }, delete: { _ in
            stored = nil
            return errSecSuccess
        })
        #expect(status == errSecInteractionNotAllowed)
        #expect(stored == Data("original".utf8))
    }

    @Test func keychainAddsOnlyMissingRecordsAndClearsExplicitly() {
        let addStatus = Keychain.save("new-value", for: "test", update: { _, _ in
            errSecItemNotFound
        }, add: { entry in
            let attributes = entry as NSDictionary
            #expect(attributes[kSecValueData as String] as? Data == Data("new-value".utf8))
            return errSecSuccess
        }, delete: { _ in
            Issue.record("Adding a credential must not delete a record")
            return errSecSuccess
        })
        #expect(addStatus == errSecSuccess)

        let removeStatus = Keychain.save("", for: "test", update: { _, _ in
            Issue.record("Explicit removal should not overwrite the record")
            return errSecSuccess
        }, add: { _ in
            Issue.record("Explicit removal should not create a record")
            return errSecSuccess
        }, delete: { _ in errSecInteractionNotAllowed })
        #expect(removeStatus == errSecInteractionNotAllowed)
    }

    @Test func keychainServicesUseTheActualAppIdentifier() {
        #expect(Keychain.serviceName(bundleIdentifier: nil) == "console.reachy.mini")
        #expect(Keychain.serviceName(bundleIdentifier: "console.reachy.mini.beta") == "console.reachy.mini.beta")
    }

    private func client(action: String) -> BridgeClient {
        let base = URL(string: "http://127.0.0.1:1/")!
        return BridgeClient(base: base, token: "test") { request in
            let url = request.url ?? base
            let response = HTTPURLResponse(url: url, statusCode: 200, httpVersion: nil, headerFields: nil)!
            // No state change is needed after the test action; the failing snapshot read is ignored.
            return (url.path == "/api/state" ? Data() : Data(action.utf8), response)
        }
    }
}
