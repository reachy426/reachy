import Foundation

nonisolated struct Limits: Codable, Sendable {
    var pitch: Double
    var roll: Double
    var yaw: Double
    var antenna: Double
    var bodyYaw: Double
    var rateDegS: Double
}

nonisolated struct SessionSnapshot: Codable, Sendable {
    var mode: String?
    var active: Bool
    var state: String
    var rms: Double
    var music: Bool
    var moveParts: [String]
    var fx: String?
    var fxParams: [String: Double]
    var ttsReady: Bool
    var ttsEngine: String? = nil
    var llmEngine: String?
    var vision: Bool
    var error: String
    var muted: Bool? = nil

    static let idle = SessionSnapshot(mode: nil, active: false, state: "OFF", rms: 0, music: false,
                                      moveParts: [], fx: nil, fxParams: [:], ttsReady: false,
                                      llmEngine: nil, vision: false, error: "")
}

nonisolated struct DaemonInfo: Codable, Sendable {
    var host: String
    var port: Int
    var reachable: Bool
}

nonisolated struct BridgeState: Codable, Sendable {
    var version: String
    var stage: String
    var error: String
    var fake: Bool
    var offline: Bool
    var serial: String
    var daemon: DaemonInfo
    var limits: Limits
    var session: SessionSnapshot?
    var hardwareError: String?
    var sessionStarting: Bool?
    var bridgeId: String? = nil
    var eventSeq: Int? = nil
    var audioWaiting: Bool? = nil

    var isConnected: Bool { daemon.reachable }
}

nonisolated struct SettingItem: Codable, Sendable, Identifiable {
    var env: String
    var group: String
    var label: String
    var type: String
    var restart: String
    var choices: [String]?
    var min: Double?
    var max: Double?
    var step: Double?
    var value: JSONValue
    var secret: Bool
    var fileValue: String?

    var id: String { env }

    var sliderStep: Double { step ?? (type == "int" ? 1 : 0.01) }

    var sliderRange: ClosedRange<Double>? {
        // AppKit lays out every tick of a stepped slider. Large ranges use numeric entry only.
        guard let min, let max, max > min, sliderStep > 0, (max - min) / sliderStep <= 200 else { return nil }
        return min...max
    }

    enum CodingKeys: String, CodingKey {
        case env, group, label, type, restart, choices, min, max, step, value, secret
        case fileValue = "file_value"
    }
}

nonisolated struct SettingsCatalog: Codable, Sendable {
    var groups: [String]
    var items: [SettingItem]
    var restarts: [String]
}

nonisolated struct Move: Codable, Sendable, Identifiable {
    var name: String
    var description: String
    var durationS: Double?
    var cached: Bool?

    var id: String { name }
    enum CodingKeys: String, CodingKey { case name, description, cached, durationS = "duration_s" }
}

nonisolated struct Library: Codable, Sendable {
    var emotions: [Move]
    var dances: [Move]
    var fx: [String: [String: Double]]
    var walle: [String]
    var music: [String: [String: JSONValue]]
    var drumEngines: [String]
}

nonisolated struct ServerEvent: Codable, Sendable, Identifiable {
    var seq: Int
    var t: Double
    var type: String
    var data: [String: JSONValue]
    var replay: Bool? = nil

    var id: Int { seq }
}

nonisolated struct LogsPage: Codable, Sendable {
    var events: [ServerEvent]
    var last: Int
}

nonisolated struct BridgeHandshake: Codable, Sendable {
    var port: Int
    var token: String
    var pid: Int32
    var version: String?
}

nonisolated struct LabInfo: Codable, Sendable, Identifiable {
    var id: String
    var title: String
    var desc: String
    var long: Bool
    var running: Bool
    var needsNetwork: Bool
    var blocked: String?
}

nonisolated struct LabList: Codable, Sendable { var labs: [LabInfo] }

nonisolated struct SettingsPatchResult: Codable, Sendable {
    struct Change: Codable, Sendable {
        var key: String
        var before: String?
        var after: String?
    }
    var applied: [String]
    var diff: [Change]
    var needsRestart: [String]
    var secretsAccepted: [String]?
    var restartQueued: Bool?
    var written: [Change]?
}

nonisolated struct BridgeError: Codable, Sendable {
    var code: String?
    var message: String
}
