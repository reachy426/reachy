import Foundation

extension AppModel {
    func nextSnapshotRequest() -> Int {
        snapshotRequest += 1
        return snapshotRequest
    }

    @discardableResult
    func applySnapshot(_ snapshot: BridgeState, request: Int, replacingSource: Bool = false) -> Bool {
        guard request > lastSnapshotRequest else { return false }
        if replacingSource {
            resetBridgeSource()
        } else {
            if let bridgeId = state?.bridgeId, snapshot.bridgeId != bridgeId { return false }
            if let sequence = snapshot.eventSeq {
                guard sequence >= max(state?.eventSeq ?? 0, stateEventSeq) else { return false }
            } else if state?.eventSeq != nil {
                return false
            }
        }
        lastSnapshotRequest = request
        if !snapshot.error.isEmpty || errorText == state?.error { errorText = snapshot.error }
        state = snapshot
        if session.active && snapshot.session?.active != true { clearLiveEvents() }
        session = snapshot.session ?? .idle
        stage = snapshot.stage
        offline = snapshot.offline
        connected = snapshot.isConnected
        sessionStarting = snapshot.sessionStarting ?? false
        return true
    }

    func refreshState() async {
        guard let client else { return }
        try? await fetchState(client)
    }

    func fetchState(_ client: BridgeClient, gap: BridgeHistoryGap? = nil, coveringReplay: Int? = nil) async throws {
        guard isCurrent(client), !Task.isCancelled else { throw CancellationError() }
        let request = nextSnapshotRequest()
        let snapshot = try await client.get("/api/state", as: BridgeState.self, timeout: 2)
        guard isCurrent(client), !Task.isCancelled else { throw CancellationError() }
        if let gap {
            guard recoverGap(gap, snapshot: snapshot, request: request) else {
                throw BridgeFailure(message: "事件流快照尚未同步")
            }
        } else {
            _ = applySnapshot(snapshot, request: request)
            if let coveringReplay, let current = state?.eventSeq,
               current < coveringReplay || state?.bridgeId != snapshot.bridgeId {
                throw BridgeFailure(message: "事件流快照尚未同步")
            }
        }
    }

    @discardableResult
    func recoverGap(_ gap: BridgeHistoryGap, snapshot: BridgeState, request: Int) -> Bool {
        guard let sequence = snapshot.eventSeq, sequence >= gap.latest else { return false }
        let replacingSource = lastSeq > gap.latest
        let applied = applySnapshot(snapshot, request: request, replacingSource: replacingSource)
        guard applied || (!replacingSource && state?.bridgeId == snapshot.bridgeId
                          && (state?.eventSeq ?? -1) >= gap.latest) else { return false }
        clearLiveEvents()
        lastSeq = gap.resumeAfter
        return true
    }

    func resetBridgeSource() {
        lastSeq = 0
        stateEventSeq = 0
        state = nil
        session = .idle
        settings = nil
        library = nil
        labs = []
        labsRequest += 1
        logs = []
        transcript = []
        stageTrail = []
        labLines = [:]
        musicLine = ""
        lastPatch = nil
        clearLiveEvents()
        errorText = ""
        offline = false
        connected = false
        sessionStarting = false
    }

    func loadCatalogs() async {
        guard let client, !Task.isCancelled else { return }
        let bridgeId = state?.bridgeId
        let settings = try? await client.get("/api/catalog/settings", as: SettingsCatalog.self)
        guard isCurrent(client), state?.bridgeId == bridgeId, !Task.isCancelled else { return }
        self.settings = settings
        let library = try? await client.get("/api/catalog/library", as: Library.self)
        guard isCurrent(client), state?.bridgeId == bridgeId, !Task.isCancelled else { return }
        self.library = library
        await refreshLabs(client)
    }

    func refreshLabs() async {
        guard let client else { return }
        await refreshLabs(client)
    }

    func refreshLabs(_ client: BridgeClient) async {
        guard isCurrent(client), !Task.isCancelled else { return }
        labsRequest += 1
        let request = labsRequest
        let labs = try? await client.get("/api/labs", as: LabList.self)
        guard isCurrent(client), request == labsRequest, !Task.isCancelled, let labs else { return }
        self.labs = labs.labs
    }
}
