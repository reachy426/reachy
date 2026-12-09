import Foundation
import Testing

@testable import ReachyConsole

@Suite("Bridge transport recovery")
@MainActor
struct SwiftTransportRegressionTests {
    @Test func `replayed state cannot replace a newer snapshot but retains history`() throws {
        let model = AppModel()
        var current = try snapshot(id: "bridge", sequence: 10, stage: "session_ready")
        var session = SessionSnapshot.idle
        session.active = true
        session.state = "LISTENING"
        current.session = session
        #expect(model.applySnapshot(current, request: model.nextSnapshotRequest()))

        model.apply(event(9, "stage", ["stage": .string("closed"), "message": .string("old error")], replay: true))
        model.apply(event(10, "telemetry", ["active": .bool(false), "state": .string("OFF")]))
        model.apply(event(11, "telemetry", ["active": .bool(false), "state": .string("OFF")], replay: true))
        model.apply(event(12, "transcript", ["role": .string("assistant"), "text": .string("past reply")], replay: true))

        #expect(model.stage == "session_ready")
        #expect(model.session.active && model.session.state == "LISTENING")
        #expect(model.errorText.isEmpty)
        #expect(model.stageTrail == ["closed"])
        #expect(model.transcript.map(\.text) == ["past reply"])
        model.apply(event(13, "telemetry", ["active": .bool(true), "state": .string("SPEAKING")]))
        #expect(model.session.state == "SPEAKING")
    }

    @Test func `slow polls cannot overwrite acknowledged backend state or newer events`() throws {
        let model = AppModel()
        var current = try snapshot(id: "current", sequence: 20, stage: "session_start")
        let olderRequest = model.nextSnapshotRequest()
        let newerRequest = model.nextSnapshotRequest()
        current.audioWaiting = true
        #expect(model.applySnapshot(current, request: newerRequest))
        current.audioWaiting = false
        #expect(!model.applySnapshot(current, request: olderRequest))
        #expect(model.audioWaiting)

        model.apply(event(21, "stage", ["stage": .string("session_ready")]))
        #expect(!model.applySnapshot(current, request: model.nextSnapshotRequest()))
        let wrongSource = try snapshot(id: "replaced", sequence: 90, stage: "closing")
        #expect(!model.applySnapshot(wrongSource, request: model.nextSnapshotRequest()))
        #expect(model.stage == "session_ready")
        #expect(model.audioWaiting)
    }

    @Test func `a slow poll cannot undo the new local voice fallback`() throws {
        let model = AppModel()
        var cloud = try snapshot(id: "current", sequence: 20, stage: "session_ready")
        var session = SessionSnapshot.idle
        session.active = true
        session.ttsEngine = "s3-pro-free"
        cloud.session = session
        #expect(model.applySnapshot(cloud, request: model.nextSnapshotRequest()))
        let inFlightPoll = model.nextSnapshotRequest()

        model.apply(event(21, "tts", ["event": .string("fallback"), "engine": .string("local"),
                                     "message": .string("Switched to local voice")]))
        #expect(!model.applySnapshot(cloud, request: inFlightPoll))
        #expect(model.session.ttsEngine == "local")
        #expect(model.errorText == "Switched to local voice")
    }

    @Test func `an expired cursor recovers retained logs without reviving expired state`() throws {
        let model = AppModel()
        let initial = try snapshot(id: "current", sequence: 2, stage: "connected")
        #expect(model.applySnapshot(initial, request: model.nextSnapshotRequest()))
        model.apply(event(2, "log", ["line": .string("seen")]))
        let gap = try gap(oldest: 7, latest: 9)
        let current = try snapshot(id: "current", sequence: 10, stage: "session_ready")
        #expect(model.recoverGap(gap, snapshot: current, request: model.nextSnapshotRequest()))
        model.apply(event(7, "stage", ["stage": .string("closed")], replay: true))
        model.apply(event(7, "stage", ["stage": .string("duplicate")], replay: true))
        model.apply(event(8, "log", ["line": .string("retained")], replay: true))
        #expect(model.logs.map(\.id) == [2, 7, 8])
        #expect(model.stage == "session_ready")
        #expect(model.stageTrail == ["closed"])
    }

    @Test func `a future cursor resets log identity before accepting reused sequence numbers`() throws {
        let model = AppModel()
        let old = try snapshot(id: "old", sequence: 17, stage: "closed")
        #expect(model.applySnapshot(old, request: model.nextSnapshotRequest()))
        model.apply(event(1, "log", ["line": .string("old source")]))
        model.apply(event(17, "transcript", ["text": .string("old source")]))
        let gap = try gap(oldest: 1, latest: 1)
        let current = try snapshot(id: "current", sequence: 1, stage: "connected")
        let oldRequest = model.nextSnapshotRequest()
        #expect(model.recoverGap(gap, snapshot: current, request: model.nextSnapshotRequest()))
        #expect(!model.applySnapshot(old, request: oldRequest))
        model.apply(event(1, "log", ["line": .string("new source")], replay: true))
        #expect(model.logs.compactMap { $0.data["line"]?.string } == ["new source"])
        #expect(model.transcript.isEmpty)
        #expect(model.stage == "connected")
    }

    @Test func `a state request suspended across shutdown cannot populate the replacement`() async throws {
        let model = AppModel(preferences: .init())
        let base = try #require(URL(string: "http://127.0.0.1:1/"))
        let response = try #require(HTTPURLResponse(url: base, statusCode: 200, httpVersion: nil, headerFields: nil))
        let oldState = try snapshot(id: "old", sequence: 50, stage: "session_ready")
        let current = try snapshot(id: "new", sequence: 1, stage: "connected")
        let oldData = try JSONEncoder().encode(oldState)
        let newData = try JSONEncoder().encode(current)
        let (started, markStarted) = AsyncStream<Void>.makeStream()
        let (deliveries, deliver) = AsyncStream<Data>.makeStream()
        defer { deliver.finish(); markStarted.finish() }
        model.client = BridgeClient(base: base, token: "old") { _ in
            markStarted.yield(())
            var deliveries = deliveries.makeAsyncIterator()
            guard let payload = await deliveries.next() else { throw CancellationError() }
            return (payload, response)
        }
        let suspended = Task { await model.refreshState() }
        var requests = started.makeAsyncIterator()
        _ = await requests.next()
        await model.shutdown()
        model.client = BridgeClient(base: base, token: "new") { _ in (newData, response) }
        deliver.yield(oldData)
        await suspended.value
        #expect(model.state == nil)
        #expect(model.stage == "init")
        await model.refreshState()
        #expect(model.state?.bridgeId == "new")
        #expect(model.stage == "connected")
    }

    @Test func `production selects Mac audio and demo opens no devices`() {
        let handshake = FileManager.default.temporaryDirectory.appendingPathComponent("test-handshake.json")
        var config = BridgeProcess.Config(python: "/usr/bin/python3", repo: "/tmp", serial: "auto", demo: false, secrets: [:])
        let production = config.arguments(handshake: handshake)
        #expect(production.contains("--mac-audio"))
        #expect(!production.contains("--fake-mini"))
        config.demo = true
        let demo = config.arguments(handshake: handshake)
        #expect(demo.contains("--fake-mini"))
        #expect(!demo.contains("--mac-audio"))
    }

    @Test func `audio retries uncertain delivery and coalesces to the newest devices`() {
        let builtIn = AudioAvailabilityReport.Availability.available(.init(input: 1, output: 2))
        let headset = AudioAvailabilityReport.Availability.available(.init(input: 3, output: 4))
        var report = AudioAvailabilityReport()
        report.desired = builtIn
        let firstAcknowledged = report.receive(true, for: builtIn)
        #expect(firstAcknowledged)
        #expect(report.pending == nil)

        report.desired = .unavailable
        let inFlight = report.pending
        report.desired = headset
        report.desired = builtIn
        #expect(inFlight == .unavailable)
        let timeoutAcknowledged = report.receive(nil, for: .unavailable)
        #expect(!timeoutAcknowledged)
        #expect(report.pending == builtIn)
        let mismatchAcknowledged = report.receive(false, for: builtIn)
        #expect(!mismatchAcknowledged)
        #expect(report.pending == builtIn)
        let retryAcknowledged = report.receive(true, for: builtIn)
        #expect(retryAcknowledged)
        report.desired = headset
        #expect(report.pending == headset)
    }

    private func snapshot(id: String, sequence: Int, stage: String) throws -> BridgeState {
        var state = try JSONDecoder().decode(BridgeState.self, from: fixture("state"))
        state.bridgeId = id
        state.eventSeq = sequence
        state.stage = stage
        state.error = ""
        return state
    }

    private func event(_ sequence: Int, _ type: String, _ data: [String: JSONValue], replay: Bool = false) -> ServerEvent {
        ServerEvent(seq: sequence, t: 0, type: type, data: data, replay: replay)
    }

    private func gap(oldest: Int, latest: Int) throws -> BridgeHistoryGap {
        try #require(BridgeHistoryGap(event: event(0, "socket", ["state": .string("gap"),
                                                                 "oldest": .number(Double(oldest)),
                                                                 "latest": .number(Double(latest))])))
    }
}
