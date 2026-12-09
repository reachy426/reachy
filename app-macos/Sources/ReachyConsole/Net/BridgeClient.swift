import Foundation

/// 本地 bridge 的 HTTP 客户端：全部命令走这里，错误统一转成 `BridgeFailure`。
nonisolated struct BridgeClient: Sendable {
    let base: URL
    let token: String
    private let transport: @Sendable (URLRequest) async throws -> (Data, URLResponse)

    init(base: URL, token: String,
         transport: @escaping @Sendable (URLRequest) async throws -> (Data, URLResponse) = {
             try await URLSession.shared.data(for: $0)
         }) {
        self.base = base
        self.token = token
        self.transport = transport
    }

    func get<T: Decodable>(_ path: String, as type: T.Type = T.self, timeout: TimeInterval = 120) async throws -> T {
        try await send(path: path, method: "GET", body: nil, timeout: timeout)
    }

    func post<T: Decodable>(_ path: String, body: [String: Any]? = nil,
                            as type: T.Type = T.self) async throws -> T {
        try await send(path: path, method: "POST", body: body)
    }

    func patch<T: Decodable>(_ path: String, body: [String: Any],
                             as type: T.Type = T.self) async throws -> T {
        try await send(path: path, method: "PATCH", body: body)
    }

    private func send<T: Decodable>(path: String, method: String,
                                    body: [String: Any]?, timeout: TimeInterval = 120) async throws -> T {
        guard let url = URL(string: path, relativeTo: base) else { throw BridgeFailure(message: "非法路径 \(path)") }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.timeoutInterval = timeout
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await transport(request)
        } catch {
            throw BridgeFailure(message: "无法连接本地后端：\(error.localizedDescription)")
        }
        guard let http = response as? HTTPURLResponse else {
            throw BridgeFailure(message: "响应异常")
        }
        guard (200..<300).contains(http.statusCode) else {
            if let error = try? JSONDecoder().decode(BridgeError.self, from: data) {
                throw BridgeFailure(message: error.message, code: error.code ?? "http",
                                    status: http.statusCode)
            }
            let text = String(data: data, encoding: .utf8) ?? ""
            throw BridgeFailure(message: "HTTP \(http.statusCode)：\(text.prefix(200))",
                                status: http.statusCode)
        }
        if T.self == EmptyReply.self, let empty = EmptyReply() as? T {
            return empty
        }
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw BridgeFailure(message: "响应解析失败：\(error)")
        }
    }
}

nonisolated struct EmptyReply: Codable, Sendable {}

private nonisolated struct ActionReply: Decodable {
    let ok: Bool
}

extension BridgeClient {
    func connect() async throws { _ = try await post("/api/session/connect", as: EmptyReply.self) }
    func stop() async throws { _ = try await post("/api/session/stop", as: EmptyReply.self) }
    func panic() async throws { _ = try await post("/api/panic", as: EmptyReply.self) }

    func action(_ path: String, body: [String: Any], denied: String) async throws {
        let reply = try await post(path, body: body, as: ActionReply.self)
        guard reply.ok else {
            throw BridgeFailure(message: denied, code: "action_denied")
        }
    }
}

struct BridgeFailure: Error, Sendable, LocalizedError {
    var message: String
    var code: String = "bridge"
    var status: Int = 0
    var errorDescription: String? { message }
}
