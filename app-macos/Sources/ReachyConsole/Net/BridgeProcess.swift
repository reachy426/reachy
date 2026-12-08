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
        process.arguments = ["-u", "-m", "app.bridge", "--handshake", handshakeFile.path]
            + (config.demo ? ["--fake-mini"] : [])
        process.currentDirectoryURL = URL(fileURLWithPath: config.repo)
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONUNBUFFERED"] = "1"
        environment["REACHY_SERIAL"] = config.serial
        for (key, value) in config.secrets where !value.isEmpty {
            environment[key] = value
        }
        process.environment = environment
        process.standardOutput = log
        process.standardError = log
        try process.run()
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

    var lastExit: Int32 { 0 }

    func tail(_ lines: Int = 25) -> String {
        guard let logPath, let text = try? String(contentsOf: logPath, encoding: .utf8) else {
            return ""
        }
        return text.split(separator: "\n").suffix(lines).joined(separator: "\n")
    }

    func terminate() {
        guard let process, process.isRunning else { return }
        process.terminate()
        let deadline = Date().addingTimeInterval(5)
        while process.isRunning && Date() < deadline {
            usleep(100_000)
        }
        if process.isRunning { kill(process.processIdentifier, SIGKILL) }
        handshake = nil
    }
}
