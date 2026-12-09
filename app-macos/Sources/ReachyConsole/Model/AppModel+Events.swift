import Foundation

/// 事件流：补洞、去重、按类型分发。日志与转写各自有上限，避免长跑吃内存。
extension AppModel {
    func startStream(base: URL, token: String) {
        streamTask?.cancel()
        streamTask = Task { [weak self] in
            guard let self else { return }
            let stream = await socket.events(base: base, token: token)
            for await event in stream {
                await MainActor.run { self.apply(event) }
            }
        }
    }

    func apply(_ event: ServerEvent) {
        guard event.seq > 0 else {
            if event.data["state"]?.string == "disconnected" {
                dialogue = .init()
                conversationLatency = .init()
                musicBeat = .init()
                musicText = .init()
                tapStatus = nil
                stage = "reconnecting"
            }
            return
        }
        guard event.seq > lastSeq else { return }
        if lastSeq > 0 && event.seq != lastSeq + 1 {
            dialogue = .init()
            conversationLatency = .init()
            musicBeat = .init()
            musicText = .init()
        }
        lastSeq = event.seq
        record(event)
    }

    private func record(_ event: ServerEvent) {
        if !["telemetry", "dialogue", "music_beat", "music_lyrics"].contains(event.type) {
            logs.append(event)
            if logs.count > 800 { logs.removeFirst(logs.count - 800) }
        }
        switch event.type {
        case "stage":
            if let value = event.data["stage"]?.string {
                stage = value
                if event.replay != true {
                    if value == "connected" { connected = true }
                    if ["hardware_error", "closed"].contains(value) { connected = false }
                }
                if ["session_start", "session_stopped", "homed", "closed", "error"].contains(value) {
                    musicBeat = .init()
                    musicText = .init()
                }
                if ["session_stopped", "homed", "closed", "error"].contains(value) {
                    dialogue = .init()
                    tapStatus = nil
                }
                stageTrail.append(value)
                if stageTrail.count > 12 { stageTrail.removeFirst() }
            }
            if let message = event.data["message"]?.string { errorText = message }
        case "telemetry":
            applyTelemetry(event)
        case "dialogue":
            if event.replay != true, !stageSpeechSuppressed, let phase = event.data["phase"]?.string,
               phase != "transcript" || showMyTranscript {
                let isMeter = phase == "input" || phase == "output"
                dialogue.apply(phase, text: event.data["text"]?.string,
                               level: event.data["level"]?.double ?? 0,
                               pitch: event.data["pitch"]?.double ?? 0,
                               accent: event.data["accent"]?.double, emotion: event.data["emotion"]?.string,
                               at: isMeter ? Date(timeIntervalSince1970: event.t) : .now)
                if state?.fake == false { conversationLatency.apply(phase, at: event.t) }
            }
        case "transcript":
            if let text = event.data["text"]?.string, !text.isEmpty {
                transcript.append((event.data["role"]?.string ?? "user", text))
                if transcript.count > 200 { transcript.removeFirst(transcript.count - 200) }
            }
        case "music":
            if let line = event.data["line"]?.string { musicLine = line }
            if event.data["event"]?.string == "tap", let status = event.data["status"]?.string {
                tapStatus = AudioTapStatus(rawValue: status)
            }
        case "music_beat":
            musicBeat.apply(event)
        case "music_lyrics":
            if event.replay != true {
                musicText = MusicStageText(title: event.data["title"]?.string?.nonEmpty,
                                           line: event.data["line"]?.string?.nonEmpty)
            }
        case "lab":
            applyLab(event)
        case "error":
            if event.data["where"]?.string == "session" { dialogue = .init() }
            if let message = event.data["message"]?.string { errorText = message }
        case "state":
            if let value = event.data["offline"]?.bool { offline = value }
        default:
            break
        }
    }

    private func applyTelemetry(_ event: ServerEvent) {
        session = SessionSnapshot(
            mode: event.data["mode"]?.string,
            active: event.data["active"]?.bool ?? false,
            state: event.data["state"]?.string ?? "OFF",
            rms: event.data["rms"]?.double ?? 0,
            music: event.data["music"]?.bool ?? false,
            moveParts: event.data["moveParts"]?.items?.compactMap(\.string) ?? [],
            fx: event.data["fx"]?.string,
            fxParams: [:],
            ttsReady: event.data["ttsReady"]?.bool ?? false,
            llmEngine: event.data["llmEngine"]?.string,
            vision: event.data["vision"]?.bool ?? false,
            error: ""
        )
        if let value = event.data["offline"]?.bool { offline = value }
        if let error = event.data["error"]?.string, !error.isEmpty { errorText = error }
    }

    private func applyLab(_ event: ServerEvent) {
        guard let id = event.data["id"]?.string, let kind = event.data["event"]?.string else { return }
        var lines = labLines[id] ?? []
        switch kind {
        case "start": lines = ["▶ 启动：\((event.data["argv"]?.items ?? []).map(\.display).joined(separator: " "))"]
        case "line": if let line = event.data["line"]?.string { lines.append(line) }
        case "exit":
            let code = event.data["code"]?.double ?? -1
            lines.append(code == 0 ? "✔ 结束（0）" : "✘ 结束（\(Int(code))）")
        case "cancelled": lines.append("⏹ 已取消")
        default: break
        }
        if lines.count > 400 { lines.removeFirst(lines.count - 400) }
        labLines[id] = lines
        Task { await refreshLabs() }
    }

    /// 供界面筛选的日志子集。
    func filteredLogs(level: String, query: String) -> [ServerEvent] {
        logs.filter { event in
            guard event.type == "log" else { return level == "all" && query.isEmpty }
            let line = event.data["line"]?.string ?? ""
            if !query.isEmpty && !line.localizedCaseInsensitiveContains(query) { return false }
            switch level {
            case "error": return event.data["level"]?.string == "error"
            case "warn": return event.data["level"]?.string == "warn"
            case "info": return event.data["level"]?.string == "info"
            default: return true
            }
        }
    }
}
