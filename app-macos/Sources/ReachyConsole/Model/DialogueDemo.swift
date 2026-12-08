import AVFoundation
import Foundation
import Observation

@Observable final class DialogueDemo {
    static let lines = [
        ("hello-zh", "你好，我是小瑞。很高兴见到你。"),
        ("hello-en", "And yes, we can talk in English too."),
    ]

    private(set) var dialogue = DialogueStageState()
    private(set) var running = false
    private(set) var failure: String?
    private var task: Task<Void, Never>?
    private var player: AVAudioPlayer?

    func start() {
        guard !running else { return }
        failure = nil
        running = true
        task = Task { [weak self] in
            await self?.play()
        }
    }

    func stop() {
        task?.cancel()
        player?.stop()
        player = nil
        task = nil
        running = false
        dialogue = .init()
    }

    func hideTranscript() { dialogue.clearTranscript() }

    private func play() async {
        dialogue.apply("listening")
        do {
            for level in [0.04, 0.09, 0.06, 0.12, 0.05] {
                dialogue.apply("input", level: level)
                try await Task.sleep(for: .milliseconds(140))
            }
            dialogue.apply("transcript", text: "小瑞，你可以用中文和英文跟我聊天吗？")
            dialogue.apply("thinking")
            try await Task.sleep(for: .milliseconds(550))
            for (file, text) in Self.lines {
                try Task.checkCancellation()
                guard let url = ConsoleAssets.bundle.url(forResource: file, withExtension: "wav", subdirectory: "Demo") else {
                    throw CocoaError(.fileNoSuchFile)
                }
                let audio = try AVAudioPlayer(contentsOf: url)
                player = audio
                audio.isMeteringEnabled = true
                guard audio.play() else { throw CocoaError(.fileReadUnknown) }
                dialogue.apply("caption", text: text)
                while audio.isPlaying {
                    audio.updateMeters()
                    let power = Double(audio.averagePower(forChannel: 0))
                    dialogue.apply("output", level: pow(10, power / 20))
                    try await Task.sleep(for: .milliseconds(50))
                }
                dialogue.apply("ready")
                try await Task.sleep(for: .milliseconds(130))
            }
            stop()
        } catch is CancellationError {
            // stop() already reset the stage; do not touch a newer demo.
        } catch {
            failure = "无法播放演示音频，请检查 Mac 的声音输出。"
            stop()
        }
    }
}
