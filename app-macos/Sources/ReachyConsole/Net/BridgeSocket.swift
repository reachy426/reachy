import Foundation

/// WebSocket 事件流：断线指数退避重连，`seq` 由上层去重。
actor BridgeSocket {
    private var task: URLSessionWebSocketTask?
    private var session: URLSession?
    private var continuation: AsyncStream<ServerEvent>.Continuation?
    private var running = false

    func events(base: URL, token: String) -> AsyncStream<ServerEvent> {
        stop()
        let (stream, continuation) = AsyncStream<ServerEvent>.makeStream(bufferingPolicy: .bufferingNewest(1024))
        self.continuation = continuation
        running = true
        Task { await self.pump(base: base, token: token) }
        return stream
    }

    private func pump(base: URL, token: String) async {
        var attempt = 0
        while running {
            do {
                try await connect(base: base, token: token)
                attempt = 0
                while running {
                    let message = try await task?.receive()
                    guard let message else { break }
                    switch message {
                    case .string(let text):
                        if let event = try? JSONDecoder().decode(ServerEvent.self,
                                                                 from: Data(text.utf8)) {
                            continuation?.yield(event)
                        }
                    case .data(let data):
                        if let event = try? JSONDecoder().decode(ServerEvent.self, from: data) {
                            continuation?.yield(event)
                        }
                    @unknown default:
                        break
                    }
                }
            } catch {
                continuation?.yield(ServerEvent(seq: -1, t: Date().timeIntervalSince1970,
                                                type: "socket", data: ["state": .string("disconnected")]))
            }
            guard running else { break }
            attempt += 1
            let delay = min(10.0, pow(2.0, Double(attempt)))
            try? await Task.sleep(for: .milliseconds(Int(delay * 200)))
        }
    }

    private func connect(base: URL, token: String) async throws {
        var components = URLComponents(url: base.appendingPathComponent("api/events"),
                                       resolvingAgainstBaseURL: false)
        components?.scheme = "ws"
        components?.queryItems = [URLQueryItem(name: "token", value: token)]
        guard let url = components?.url else { throw BridgeFailure(message: "WS 地址非法") }
        let session = URLSession(configuration: .ephemeral)
        let task = session.webSocketTask(with: url)
        task.resume()
        self.session = session
        self.task = task
        // 握手确认：读一条历史事件即认为通道可用，失败会抛到上层重连。
        let first = try await task.receive()
        if case .string(let text) = first,
           let event = try? JSONDecoder().decode(ServerEvent.self, from: Data(text.utf8)) {
            continuation?.yield(event)
        }
    }

    func stop() {
        running = false
        task?.cancel(with: .goingAway, reason: nil)
        task = nil
        session?.invalidateAndCancel()
        session = nil
        continuation?.finish()
        continuation = nil
    }
}
