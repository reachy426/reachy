import Foundation
import Security

/// 命令面：全部经 `call` 统一错误处理，成功后刷新一次状态。
extension AppModel {
    func connect() async {
        if client == nil { await bootstrap() }
        else { await call { try await $0.connect() } }
    }

    @discardableResult
    func startSession(mode: String? = nil) async -> Bool {
        guard !launchWithoutRobot else { return false }
        if demo.running { demo.stop() }
        stageSpeechSuppressed = false
        let chosen = mode ?? lastMode
        let accepted = await call { client in
            try await client.post("/api/session/start",
                                  body: ["mode": chosen, "fx": self.fxPreset], as: EmptyReply.self)
        } != nil
        if accepted, mode != nil { lastMode = chosen }
        return accepted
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

    var canPlayMotorMoves: Bool { session.active && connected && state?.fake == false }

    func play(kind: String, name: String) async -> Bool {
        if kind == "emotion" || kind == "dance", !canPlayMotorMoves {
            errorText = "连接真机并开始互动后可播放动作"
            return false
        }
        return await call { client in
            try await client.action("/api/actions/play", body: ["kind": kind, "name": name],
                                    denied: "未能播放该动作，请检查互动模式后重试")
        } != nil
    }

    func say(_ text: String) async {
        await call { client in
            try await client.action("/api/actions/say", body: ["text": text],
                                    denied: "未能试听，请确认语音对话已就绪后重试")
        }
    }

    func sendStageText(_ text: String) async -> Bool {
        await call { client in
            try await client.action("/api/actions/chat", body: ["text": text], denied: "未能发送，请重试。")
        } != nil
    }

    func setOutputMuted(_ muted: Bool) async {
        guard !mutePending else { return }
        mutePending = true
        defer { mutePending = false }
        await call { client in
            try await client.action("/api/actions/mute", body: ["muted": muted], denied: "未能切换静音。")
        }
    }

    func setFX(_ preset: String) async {
        guard await call({ client in
            try await client.action("/api/actions/fx", body: ["preset": preset],
                                    denied: "未能切换声线，请确认语音对话已就绪后重试")
        }) != nil else { return }
        selectedFX = preset
    }

    func setFXParams(_ params: [String: Double]) async {
        await call { client in
            try await client.action("/api/actions/fx", body: ["params": params],
                                    denied: "未能更新声线参数，请确认语音对话已就绪后重试")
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
        let result: SettingsPatchResult? = await call { client in
            let body: [String: Any] = ["values": values, "persist": persist, "restart": restart]
            return try await client.patch("/api/settings", body: body)
        }
        guard let result, let client else { return false }
        let bridgeId = state?.bridgeId
        await loadCatalogs()
        guard isCurrent(client), state?.bridgeId == bridgeId, !Task.isCancelled else { return false }
        lastPatch = result
        return true
    }

    func saveSecrets(_ values: [String: String]) -> [String: OSStatus] {
        var failures: [String: OSStatus] = [:]
        for (key, value) in values {
            let status = Keychain.save(value, for: key)
            if status != errSecSuccess { failures[key] = status }
        }
        return failures
    }

    var secrets: [String: String] { Keychain.all() }
    var fxPreset: String { session.fx ?? selectedFX }
    var processRunning: Bool { process != nil }


    @discardableResult
    func call<T>(_ body: (BridgeClient) async throws -> T) async -> T? {
        guard let client else {
            errorText = "后端未就绪"
            return nil
        }
        do {
            let result = try await body(client)
            guard isCurrent(client), !Task.isCancelled else { return nil }
            await refreshState()
            return isCurrent(client) && !Task.isCancelled ? result : nil
        } catch {
            if isCurrent(client), !Task.isCancelled { errorText = error.localizedDescription }
            return nil
        }
    }
}
