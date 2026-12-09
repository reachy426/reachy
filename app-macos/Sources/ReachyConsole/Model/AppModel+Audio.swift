import AVFoundation

struct AudioAvailabilityReport {
    enum Availability: Equatable {
        case unavailable
        case available(AudioDeviceMonitor.Devices)

        var available: Bool {
            if case .available = self { return true }
            return false
        }
    }

    var desired: Availability?
    private var acknowledged: Availability?

    var pending: Availability? { desired == acknowledged ? nil : desired }

    @discardableResult
    mutating func receive(_ reported: Bool?, for sent: Availability) -> Bool {
        // A failed response does not prove the server kept its previous state.
        let delivered = reported == sent.available
        acknowledged = delivered ? sent : nil
        return delivered
    }
}

extension AppModel {
    func startAudioMonitor(_ client: BridgeClient) {
        audioTask = Task { [weak self] in
            guard let self, let catalog = try? await client.get("/api/catalog/settings", as: SettingsCatalog.self),
                  isCurrent(client), !Task.isCancelled else { return }
            let mic = catalog.items.first { $0.env == "REACHY_MIC_ENABLED" }?.value.bool ?? true
            let inputSelected = mic && catalog.items.contains { $0.env == "REACHY_MIC_DEVICE" && !$0.value.display.isEmpty }
            let outputSelected = catalog.items.contains { $0.env == "REACHY_OUTPUT_DEVICE" && !$0.value.display.isEmpty }
            for await _ in audioMonitor.changes() {
                guard isCurrent(client), !Task.isCancelled else { return }
                let devices = audioMonitor.devices(mic: mic, inputSelected: inputSelected, outputSelected: outputSelected)
                let allowed = !devices.ready ? false : mic ? await Self.microphoneAccess() : true
                guard isCurrent(client), !Task.isCancelled else { return }
                // Hardware and foreground changes may have arrived while the prompt was on screen.
                guard devices == audioMonitor.devices(mic: mic, inputSelected: inputSelected,
                                                       outputSelected: outputSelected) else { continue }
                audioIssue = !devices.ready ? (mic ? "等待 Mac 麦克风和扬声器" : "等待 Mac 扬声器")
                    : allowed ? nil : "请在系统设置中允许麦克风访问"
                audioAvailability.desired = allowed ? .available(devices) : .unavailable
                if audioReportTask == nil && audioAvailability.pending != nil {
                    audioReportTask = Task { [weak self] in await self?.deliverAudioAvailability(client) }
                }
            }
        }
    }

    private func deliverAudioAvailability(_ client: BridgeClient) async {
        var failures = 0
        while isCurrent(client), !Task.isCancelled {
            guard let target = audioAvailability.pending else {
                audioReportTask = nil
                try? await fetchState(client)
                return
            }
            let reply = try? await client.post("/api/session/audio", body: ["available": target.available],
                                               as: AudioAvailabilityReply.self)
            guard isCurrent(client), !Task.isCancelled else { return }
            if audioAvailability.receive(reply?.available, for: target) {
                failures = 0
            } else if audioAvailability.desired == target {
                failures = min(failures + 1, 4)
                try? await Task.sleep(for: .milliseconds(125 << failures))
            } else {
                failures = 0
            }
        }
    }

    private static func microphoneAccess() async -> Bool {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: return true
        case .notDetermined:
            // A development `swift run` has no bundle usage description; Python inherits the terminal's access.
            guard Bundle.main.object(forInfoDictionaryKey: "NSMicrophoneUsageDescription") != nil else { return true }
            return await AVCaptureDevice.requestAccess(for: .audio)
        default: return false
        }
    }
}

private nonisolated struct AudioAvailabilityReply: Decodable {
    let available: Bool
}
