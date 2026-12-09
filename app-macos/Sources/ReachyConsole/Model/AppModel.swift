import Foundation
import Observation

enum InteractionStartup: String, CaseIterable, Identifiable, Sendable {
    case manual, local
    case includingLive = "including_live"

    var id: Self { self }

    var title: String {
        switch self {
        case .manual: "手动启动"
        case .local: "自动启动本地对话"
        case .includingLive: "自动启动（包括千问 Live）"
        }
    }
}

/// 全部界面状态：一个实例，由 App 注入到视图树。
@Observable @MainActor
final class AppModel {
    var preferences: ConsolePreferences { didSet { preferences.save() } }

    // 本机设置（UserDefaults）
    var shortcuts = ConsoleShortcuts.load() { didSet { shortcuts.save() } }
    var pythonPath: String { didSet { store("pythonPath", pythonPath) } }
    var repoPath: String { didSet { store("repoPath", repoPath) } }
    var serial: String { didSet { store("serial", serial) } }
    var demoMode: Bool { didSet { store("demoMode", demoMode) } }
    var lastMode: String { didSet { store("lastMode", lastMode) } }
    var interactionStartup = UserDefaults.standard.string(forKey: "interactionStartup")
        .flatMap(InteractionStartup.init(rawValue:)) ?? .local {
        didSet { store("interactionStartup", interactionStartup.rawValue) }
    }

    // 后端状态
    var stage = "init"
    var errorText = ""
    var state: BridgeState?
    var session = SessionSnapshot.idle
    var settings: SettingsCatalog?
    var library: Library?
    var labs: [LabInfo] = []
    var logs: [ServerEvent] = []
    var transcript: [(role: String, text: String)] = []
    var stageTrail: [String] = []
    var labLines: [String: [String]] = [:]
    var busy = false
    var offline = false
    var musicLine = ""
    var musicBeat = MusicStageBeat()
    var musicText = MusicStageText()
    var tapStatus: AudioTapStatus?
    var lastPatch: SettingsPatchResult?
    var connected = false
    var reachyOff: Bool { !connected && !launchWithoutRobot && !demo.running && state?.fake != true }
    var audioIssue: String?
    var audioWaiting: Bool { state?.audioWaiting == true }
    var sessionStarting = false
    var mutePending = false
    let audioMonitor = AudioDeviceMonitor()
    var audioTask: Task<Void, Never>?
    var audioReportTask: Task<Void, Never>?
    var audioAvailability = AudioAvailabilityReport()
    var dialogue = DialogueStageState()
    var conversationLatency = ConversationLatency()
    var stageSpeechSuppressed = false
    let demo = DialogueDemo()
    let launchWithoutRobot = ProcessInfo.processInfo.arguments.contains("--demo")
    var showTranscriptGlow = UserDefaults.standard.object(forKey: "showTranscriptGlow") as? Bool ?? true {
        didSet { store("showTranscriptGlow", showTranscriptGlow) }
    }
    var showMyTranscript = UserDefaults.standard.bool(forKey: "showMyTranscript") {
        didSet {
            store("showMyTranscript", showMyTranscript)
            if !showMyTranscript {
                dialogue.clearTranscript()
                demo.hideTranscript()
            }
        }
    }
    var selectedFX = "eve_cute"

    var client: BridgeClient?
    var process: BridgeProcess?
    var streamTask: Task<Void, Never>?
    var pollTask: Task<Void, Never>?
    var launchTask: Task<Void, Never>?
    var shutdownTask: Task<Void, Never>?
    var restartTask: Task<Void, Never>?
    var generation = 0
    var lastSeq = 0
    var stateEventSeq = 0
    var snapshotRequest = 0
    var lastSnapshotRequest = 0
    var labsRequest = 0

    init(preferences: ConsolePreferences = .load()) {
        self.preferences = preferences
        let defaults = UserDefaults.standard
        pythonPath = defaults.string(forKey: "pythonPath") ?? BridgeProcess.defaultPython
        repoPath = BridgeProcess.testRepo ?? defaults.string(forKey: "repoPath") ?? BridgeProcess.defaultRepo
        serial = defaults.string(forKey: "serial") ?? "auto"
        demoMode = BridgeProcess.testRepo != nil || defaults.bool(forKey: "demoMode")
        lastMode = defaults.string(forKey: "lastMode") ?? "voice"
    }

    func store(_ key: String, _ value: Any) {
        UserDefaults.standard.set(value, forKey: key)
    }
}
