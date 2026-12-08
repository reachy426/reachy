import Foundation

/// 拉起并看管 `python -m app.bridge`：读握手文件拿端口与令牌，退出时收尾。
final class BridgeProcess: @unchecked Sendable {
    struct Config: Sendable {
        var python: String
        var repo: String
        var serial: String
        var demo: Bool
        var secrets: [String: String]
    }

    private(set) var handshake: BridgeHandshake?
    private var process: Process?
    private var handshakeURL: URL?
    private var logHandle: FileHandle?
    private var ownerPipe: Pipe?
    private(set) var logPath: URL?

    static var defaultPython: String {
        let path = ("~/reachy-mini-cli/.venv/bin/python" as NSString).expandingTildeInPath
        return FileManager.default.isExecutableFile(atPath: path) ? path : "/usr/bin/python3"
    }

    static var defaultRepo: String {
        ("~/Documents/ChatGPT/Reachy" as NSString).expandingTildeInPath
    }

    func launch(_ config: Config) async throws -> BridgeHandshake {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("reachy-console-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let handshakeFile = directory.appendingPathComponent("handshake.json")
        let logFile = directory.appendingPathComponent("bridge.log")
        FileManager.default.createFile(atPath: logFile.path, contents: nil)
        let log = try FileHandle(forWritingTo: logFile)
        self.logPath = logFile
        self.logHandle = log
        self.handshakeURL = handshakeFile

        let process = Process()
        process.executableURL = URL(fileURLWithPath: config.python)
        process.arguments = ["-u", "-m", "app.bridge", "--handshake", handshakeFile.path, "--watch-stdin"]
            + (config.demo ? ["--fake-mini"] : [])
        process.currentDirectoryURL = URL(fileURLWithPath: config.repo)
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONUNBUFFERED"] = "1"
        environment["REACHY_SERIAL"] = config.serial
        let tap = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/audio_tap")
        if FileManager.default.isExecutableFile(atPath: tap.path) { environment["REACHY_CONSOLE_AUDIO_TAP"] = tap.path }
        for (key, value) in config.secrets where !value.isEmpty {
            environment[key] = value
        }
        process.environment = environment
        let owner = Pipe()
        process.standardInput = owner
        process.standardOutput = log
        process.standardError = log
        try process.run()
        self.ownerPipe = owner
        self.process = process

        let deadline = Date().addingTimeInterval(30)
        while Date() < deadline {
            if let data = try? Data(contentsOf: handshakeFile),
               let decoded = try? JSONDecoder().decode(BridgeHandshake.self, from: data) {
                handshake = decoded
                return decoded
            }
            if !process.isRunning {
                throw BridgeFailure(message: "后端启动失败（退出码 \(process.terminationStatus)）\n\(tail())")
            }
            try await Task.sleep(for: .milliseconds(150))
        }
        throw BridgeFailure(message: "后端 30s 内没有写出握手文件\n\(tail())")
    }

    func tail(_ lines: Int = 25) -> String {
        guard let logPath, let text = try? String(contentsOf: logPath, encoding: .utf8) else {
            return ""
        }
        return text.split(separator: "\n").suffix(lines).joined(separator: "\n")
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
            if process.isRunning { kill(process.processIdentifier, SIGKILL) }
        }
        process = nil
        handshake = nil
        if let handshakeURL { try? FileManager.default.removeItem(at: handshakeURL) }
        try? logHandle?.close()
    }

    private func waitForExit(_ process: Process, seconds: Double) async {
        let clock = ContinuousClock()
        let deadline = clock.now + .seconds(seconds)
        while process.isRunning && clock.now < deadline && !Task.isCancelled {
            try? await Task.sleep(for: .milliseconds(100))
        }
    }
}
