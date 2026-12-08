import Foundation

/// 命令面：全部经 `call` 统一错误处理，成功后刷新一次状态。
extension AppModel {
    func connect() async {
        if client == nil { await bootstrap() }
        else { await call { try await $0.connect() } }
    }

    func startSession(mode: String? = nil) async {
        guard !launchWithoutRobot else { return }
        if demo.running { demo.stop() }
        stageSpeechSuppressed = false
        let chosen = mode ?? lastMode
        lastMode = chosen
        await call { client in
            _ = try await client.post("/api/session/start",
                                      body: ["mode": chosen, "fx": self.fxPreset], as: EmptyReply.self)
            return true
        }
    }

    func stopSession() async {
        stageSpeechSuppressed = true
        dialogue = .init()
        conversationLatency = .init()
        await call { try await $0.stop() }
    }

    func panic() async {
        if demo.running { demo.stop() }
        stageSpeechSuppressed = true
        dialogue = .init()
        conversationLatency = .init()
        guard !launchWithoutRobot, client != nil else { return }
        await call { try await $0.panic() }
    }

    func play(kind: String, name: String) async {
        await call { client in
            _ = try await client.post("/api/actions/play",
                                      body: ["kind": kind, "name": name], as: EmptyReply.self)
            return true
        }
    }

    func say(_ text: String) async {
        await call { client in
            _ = try await client.post("/api/actions/say", body: ["text": text], as: EmptyReply.self)
            return true
        }
    }

    func setFX(_ preset: String) async {
        await call { client in
            _ = try await client.post("/api/actions/fx", body: ["preset": preset], as: EmptyReply.self)
            return true
        }
        selectedFX = preset
    }

    func setFXParams(_ params: [String: Double]) async {
        await call { client in
            _ = try await client.post("/api/actions/fx", body: ["params": params], as: EmptyReply.self)
            return true
        }
    }

    func setMusic(enabled: Bool, preset: String? = nil) async {
        await call { client in
            var body: [String: Any] = ["enabled": enabled]
            if let preset { body["preset"] = preset }
            _ = try await client.post("/api/actions/music", body: body, as: EmptyReply.self)
            return true
        }
    }

    func setOffline(_ enabled: Bool) async {
        await call { client in
            _ = try await client.post("/api/offline", body: ["enabled": enabled], as: EmptyReply.self)
            return true
        }
    }

    func runLab(_ id: String, params: [String: Any] = [:]) async {
        await call { client in
            _ = try await client.post("/api/labs/\(id)/run", body: params, as: EmptyReply.self)
            return true
        }
        await refreshLabs()
    }

    func cancelLab(_ id: String) async {
        await call { client in
            _ = try await client.post("/api/labs/\(id)/cancel", as: EmptyReply.self)
            return true
        }
        await refreshLabs()
    }

    @discardableResult
    func applySettings(_ values: [String: String?], persist: Bool, restart: Bool) async -> Bool {
        var accepted = false
        await call { client in
            let body: [String: Any] = ["values": values, "persist": persist, "restart": restart]
            let result = try await client.patch("/api/settings", body: body,
                                                as: SettingsPatchResult.self)
            self.lastPatch = result
            accepted = true
            return result
        }
        if accepted { await loadCatalogs() }
        return accepted
    }

    func saveSecrets(_ values: [String: String]) {
        for (key, value) in values { Keychain.save(value, for: key) }
    }

    var secrets: [String: String] { Keychain.all() }
    var fxPreset: String { session.fx ?? selectedFX }
    var processRunning: Bool { process != nil }


    func call<T>(_ body: (BridgeClient) async throws -> T) async {
        guard let client else {
            errorText = "后端未就绪"
            return
        }
        do {
            _ = try await body(client)
            await refreshState()
        } catch {
            errorText = (error as? LocalizedError)?.errorDescription ?? "\(error)"
        }
    }
}
