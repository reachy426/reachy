import Foundation

/// One connection. A frame is pulled only once the previous frame has been applied.
nonisolated struct BridgeSocket {
    private let session: URLSession
    private let task: URLSessionWebSocketTask

    init(client: BridgeClient, since: Int) throws {
        var components = URLComponents(url: client.base.appendingPathComponent("api/events"),
                                       resolvingAgainstBaseURL: false)
        components?.scheme = "ws"
        components?.queryItems = [URLQueryItem(name: "token", value: client.token),
                                  URLQueryItem(name: "since", value: String(since))]
        guard let url = components?.url else { throw BridgeFailure(message: "WS 地址非法") }
        let session = URLSession(configuration: .ephemeral)
        self.session = session
        self.task = session.webSocketTask(with: url)
        task.resume()
    }

    func events() -> AsyncThrowingStream<ServerEvent, Error> {
        let decoder = JSONDecoder()
        return AsyncThrowingStream(unfolding: { [task] in
            try await withTaskCancellationHandler {
                let message = try await task.receive()
                try Task.checkCancellation()
                switch message {
                case .string(let text): return try decoder.decode(ServerEvent.self, from: Data(text.utf8))
                case .data(let data): return try decoder.decode(ServerEvent.self, from: data)
                @unknown default: throw BridgeFailure(message: "未知的 WebSocket 消息")
                }
            } onCancel: {
                task.cancel(with: .goingAway, reason: nil)
            }
        })
    }

    func stop() {
        task.cancel(with: .goingAway, reason: nil)
        session.invalidateAndCancel()
    }
}

nonisolated struct BridgeHistoryGap {
    let oldest: Int
    let latest: Int

    var resumeAfter: Int { oldest > 0 && oldest <= latest ? oldest - 1 : latest }

    init?(event: ServerEvent) {
        guard event.seq == 0, event.type == "socket", event.data["state"]?.string == "gap",
              case .number(let first)? = event.data["oldest"], let oldest = Int(exactly: first), oldest >= 0,
              case .number(let last)? = event.data["latest"], let latest = Int(exactly: last), latest >= 0,
              oldest - 1 <= latest else { return nil }
        self.oldest = oldest
        self.latest = latest
    }
}
