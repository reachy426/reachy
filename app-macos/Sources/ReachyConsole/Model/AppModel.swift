import Foundation
import Observation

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
    var socket = BridgeSocket()
    var process: BridgeProcess?
    var streamTask: Task<Void, Never>?
    private var pollTask: Task<Void, Never>?
    var lastSeq = 0

    init(preferences: ConsolePreferences = .load()) {
        self.preferences = preferences
        let defaults = UserDefaults.standard
        pythonPath = defaults.string(forKey: "pythonPath") ?? BridgeProcess.defaultPython
        repoPath = defaults.string(forKey: "repoPath") ?? BridgeProcess.defaultRepo
        serial = defaults.string(forKey: "serial") ?? "auto"
        demoMode = defaults.bool(forKey: "demoMode")
        lastMode = defaults.string(forKey: "lastMode") ?? "voice"
    }

    // MARK: - 启动与收尾

    func bootstrap() async {
        guard !launchWithoutRobot, process == nil else { return }
        lastSeq = 0
        conversationLatency = .init()
        stageSpeechSuppressed = false
        dialogue = .init()
        busy = true
        defer { busy = false }
        errorText = ""
        stage = "launching"
        let bridge = BridgeProcess()
        process = bridge
        do {
            let handshake = try await bridge.launch(.init(python: pythonPath, repo: repoPath,
                                                          serial: serial, demo: demoMode,
                                                          secrets: Keychain.all()))
            let base = URL(string: "http://127.0.0.1:\(handshake.port)/")!
            let client = BridgeClient(base: base, token: handshake.token)
            self.client = client
            await refreshState()
            await loadCatalogs()
            startStream(base: base, token: handshake.token)
            startPolling()
        } catch {
            errorText = (error as? LocalizedError)?.errorDescription ?? "\(error)"
            stage = "error"
            await bridge.terminate()
            process = nil
        }
    }

    func shutdown() async {
        pollTask?.cancel()
        streamTask?.cancel()
        await socket.stop()
        await process?.terminate()
        process = nil
        client = nil
        conversationLatency = .init()
        dialogue = .init()
        musicBeat = .init()
        musicText = .init()
        connected = false
    }

    func restartBridge() async {
        await shutdown()
        await bootstrap()
    }

    private func startPolling() {
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refreshState()
                try? await Task.sleep(for: .seconds(2))
            }
        }
    }

    // MARK: - 拉取

    func refreshState() async {
        guard let client else { return }
        if let snapshot = try? await client.get("/api/state", as: BridgeState.self) {
            state = snapshot
            if session.active && snapshot.session?.active != true { dialogue = .init() }
            session = snapshot.session ?? .idle
            stage = snapshot.stage
            offline = snapshot.offline
            connected = snapshot.stage == "connected" || snapshot.stage == "session_ready"
                || snapshot.stage == "session_start"
            if !snapshot.error.isEmpty { errorText = snapshot.error }
        }
    }

    func loadCatalogs() async {
        guard let client else { return }
        settings = try? await client.get("/api/catalog/settings", as: SettingsCatalog.self)
        library = try? await client.get("/api/catalog/library", as: Library.self)
        await refreshLabs()
    }

    func refreshLabs() async {
        guard let client else { return }
        labs = (try? await client.get("/api/labs", as: LabList.self))?.labs ?? []
    }

    func store(_ key: String, _ value: Any) {
        UserDefaults.standard.set(value, forKey: key)
    }
}
