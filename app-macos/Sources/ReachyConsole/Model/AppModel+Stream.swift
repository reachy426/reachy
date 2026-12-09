import Foundation

extension AppModel {
    func startStream(_ client: BridgeClient) {
        streamTask?.cancel()
        streamTask = Task { [weak self] in
            var failures = 0
            while let self, isCurrent(client), !Task.isCancelled {
                do {
                    if failures > 0 { try await fetchState(client) }
                    try await consumeEvents(client) { failures = 0 }
                } catch {
                    guard isCurrent(client), !Task.isCancelled else { return }
                    clearLiveEvents()
                    connected = false
                    stage = "reconnecting"
                    failures = min(failures + 1, 4)
                    try? await Task.sleep(for: .milliseconds(min(2_000, 250 << failures)))
                }
            }
        }
    }

    private func consumeEvents(_ client: BridgeClient, onProgress: () -> Void) async throws {
        guard isCurrent(client), !Task.isCancelled else { throw CancellationError() }
        let socket = try BridgeSocket(client: client, since: lastSeq)
        defer { socket.stop() }
        var reconciledReplay = false
        for try await event in socket.events() {
            guard isCurrent(client), !Task.isCancelled else { throw CancellationError() }
            if event.seq == 0, event.type == "socket", event.data["state"]?.string == "gap" {
                guard let gap = BridgeHistoryGap(event: event) else {
                    throw BridgeFailure(message: "事件流缺口格式错误")
                }
                let replaced = lastSeq > gap.latest
                try await fetchState(client, gap: gap)
                guard isCurrent(client), !Task.isCancelled else { throw CancellationError() }
                if replaced {
                    Task { [weak self] in
                        guard let self, isCurrent(client) else { return }
                        await loadCatalogs()
                    }
                }
                reconciledReplay = true
                continue
            }
            guard event.seq > lastSeq else { continue }
            if state?.eventSeq != nil, event.seq - 1 > lastSeq {
                // Retry from the last consumed event, so the server can replay the missing frames.
                throw BridgeFailure(message: "事件流序号不连续")
            }
            if event.replay == true, !reconciledReplay {
                // The server captured the replay before sending this frame. Fetch newer state once
                // rather than folding any of that history over the current UI.
                try await fetchState(client, coveringReplay: event.seq)
                guard isCurrent(client), !Task.isCancelled else { throw CancellationError() }
                reconciledReplay = true
            }
            if event.replay != true { reconciledReplay = false }
            apply(event)
            onProgress()
        }
        throw BridgeFailure(message: "事件流已关闭")
    }
}
