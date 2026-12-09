import Foundation

/// Owns the child and considers it ready only after an authenticated HTTP snapshot.
@MainActor
final class BridgeProcess {
    struct Config: Sendable {
        var python: String
        var repo: String
        var serial: String
        var demo: Bool
        var secrets: [String: String]
        var interactionStartup: InteractionStartup = .local

        func arguments(handshake: URL) -> [String] {
            ["-u", "-m", "app.bridge", "--handshake", handshake.path, "--watch-stdin"]
                + (demo ? ["--fake-mini"] : ["--mac-audio"])
        }
    }

    private var process: Process?
    private var directory: URL?
    private var logHandle: FileHandle?
    private var ownerPipe: Pipe?
    private var logPath: URL?

    static var defaultPython: String {
        let path = ("~/reachy-mini-cli/.venv/bin/python" as NSString).expandingTildeInPath
        return FileManager.default.isExecutableFile(atPath: path) ? path : "/usr/bin/python3"
    }

    static var testRepo: String? {
        Bundle.main.object(forInfoDictionaryKey: "ReachyTestBackend") as? String
    }

    static var defaultRepo: String {
        testRepo ?? ("~/Documents/ChatGPT/Reachy" as NSString).expandingTildeInPath
    }

    func launch(_ config: Config) async throws -> (BridgeClient, BridgeState) {
        try Task.checkCancellation()
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("reachy-console-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        self.directory = directory
        let handshakeFile = directory.appendingPathComponent("handshake.json")
        let logFile = directory.appendingPathComponent("bridge.log")
        FileManager.default.createFile(atPath: logFile.path, contents: nil)
        let log = try FileHandle(forWritingTo: logFile)
        self.logPath = logFile
        self.logHandle = log

        let process = Process()
        process.executableURL = URL(fileURLWithPath: config.python)
        process.arguments = config.arguments(handshake: handshakeFile)
        process.currentDirectoryURL = URL(fileURLWithPath: config.repo)
        process.environment = try launchEnvironment(config)
        let owner = Pipe()
        process.standardInput = owner
        process.standardOutput = log
        process.standardError = log
        try process.run()
        self.ownerPipe = owner
        self.process = process

        let clock = ContinuousClock()
        let deadline = clock.now + .seconds(30)
        var client: BridgeClient?
        var failure = "后端未写出有效的握手文件"
        while clock.now < deadline {
            try Task.checkCancellation()
            try checkRunning(process)
            if client == nil,
               let data = try? Data(contentsOf: handshakeFile),
               let handshake = try? JSONDecoder().decode(BridgeHandshake.self, from: data),
               handshake.pid == process.processIdentifier, (1...65535).contains(handshake.port),
               !handshake.token.isEmpty,
               let base = URL(string: "http://127.0.0.1:\(handshake.port)/") {
                client = BridgeClient(base: base, token: handshake.token)
            }
            if let client {
                do {
                    let state = try await client.get("/api/state", as: BridgeState.self, timeout: 1)
                    try Task.checkCancellation()
                    try checkRunning(process)
                    guard state.fake == config.demo else {
                        throw BridgeFailure(message: "后端运行模式与握手不匹配")
                    }
                    return (client, state)
                } catch {
                    try Task.checkCancellation()
                    failure = error.localizedDescription
                }
            }
            try await Task.sleep(for: .milliseconds(150))
        }
        try checkRunning(process)
        throw BridgeFailure(message: "后端 30s 内未通过 HTTP 就绪检查：\(failure)\n\(tail())")
    }

    private func launchEnvironment(_ config: Config) throws -> [String: String] {
        var environment: [String: String]
        if let testRepo = Self.testRepo {
            let home = URL(fileURLWithPath: testRepo, isDirectory: true).appendingPathComponent(".home")
            try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
            environment = ["HOME": home.path, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                           "REACHY_OFFLINE": "1", "MUSIC_META_SOURCE": "off",
                           "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"]
        } else {
            environment = ProcessInfo.processInfo.environment
            let tap = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/audio_tap")
            if FileManager.default.isExecutableFile(atPath: tap.path) {
                environment["REACHY_CONSOLE_AUDIO_TAP"] = tap.path
            }
            for (key, value) in config.secrets where !value.isEmpty {
                environment[key] = value
            }
        }
        environment["PYTHONUNBUFFERED"] = "1"
        environment["REACHY_SERIAL"] = config.serial
        environment["REACHY_CONSOLE_INTERACTION_STARTUP"] = config.interactionStartup.rawValue
        return environment
    }

    private func checkRunning(_ process: Process) throws {
        guard process.isRunning else {
            throw BridgeFailure(message: "后端启动失败（退出码 \(process.terminationStatus)）\n\(tail())")
        }
    }

    private func tail() -> String {
        guard let logPath, let file = try? FileHandle(forReadingFrom: logPath) else { return "" }
        defer { try? file.close() }
        guard let end = try? file.seekToEnd() else { return "" }
        let length = min(end, 65_536)
        try? file.seek(toOffset: end - length)
        guard let data = try? file.read(upToCount: Int(length)) else { return "" }
        return String(decoding: data, as: UTF8.self).split(separator: "\n").suffix(25).joined(separator: "\n")
    }

    func terminate() async {
        try? ownerPipe?.fileHandleForWriting.close()
        ownerPipe = nil
        if let process {
            await waitForExit(process, seconds: 12)
            if process.isRunning {
                process.terminate()
                await waitForExit(process, seconds: 2)
            }
            if process.isRunning {
                kill(process.processIdentifier, SIGKILL)
                while process.isRunning {
                    try? await Task.sleep(for: .milliseconds(100))
                }
            }
        }
        process = nil
        try? logHandle?.close()
        logHandle = nil
        if let directory { try? FileManager.default.removeItem(at: directory) }
        directory = nil
        logPath = nil
    }

    private func waitForExit(_ process: Process, seconds: Double) async {
        let clock = ContinuousClock()
        let deadline = clock.now + .seconds(seconds)
        while process.isRunning && clock.now < deadline {
            try? await Task.sleep(for: .milliseconds(100))
        }
    }
}
