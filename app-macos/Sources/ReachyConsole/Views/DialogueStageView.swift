import SwiftUI

struct DialogueStageView: View {
    @Environment(AppModel.self) private var model
    @State private var transcriptTime = Date.now

    private var state: DialogueStageState { model.demo.running ? model.demo.dialogue : model.dialogue }
    private var status: String {
        if model.demo.running { return "本机演示 · \(state.phase.label)" }
        if model.launchWithoutRobot || model.state?.fake == true { return "演示待机" }
        if model.busy { return "正在连接" }
        if !model.connected { return "未连接机器人" }
        if !model.session.active { return "已连接 · 待机" }
        return model.session.mode == "walle" ? "桌面宠物模式" : state.phase.label
    }

    var body: some View {
        GeometryReader { proxy in
            let width = min(proxy.size.width * 0.62, proxy.size.height * 3)
            let center = proxy.size.width / 2
            ZStack(alignment: .top) {
                ReachyMark(phase: state.phase, level: state.level)
                    .frame(width: width, height: width * 0.22)
                    .position(x: center, y: proxy.size.height * 0.42)
                ReachyMark(phase: .ready, level: 0, shadow: true)
                    .frame(width: width * 0.94, height: width * 0.038)
                    .position(x: center, y: proxy.size.height * 0.79)
                subtitles.padding(.top, proxy.size.height * 0.60)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("对话舞台 · \(status)")
        .task(id: state.heardUntil) {
            transcriptTime = .now
            if let expiry = state.heardUntil {
                do { try await Task.sleep(for: .seconds(max(0, expiry.timeIntervalSinceNow))) }
                catch { return }
                transcriptTime = .now
            }
        }
    }

    private var subtitles: some View {
        VStack(spacing: 8) {
            if model.showMyTranscript, let heard = state.transcript(at: transcriptTime) {
                Text("你：\(heard)").consoleFont(15).foregroundStyle(ConsolePalette.muted).lineLimit(2)
            }
            if let caption = state.caption {
                Text(caption).consoleFont(29, medium: true, relativeTo: .title)
                    .accessibilityLabel("小瑞说：\(caption)")
                    .lineLimit(3).minimumScaleFactor(0.74)
            }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: 680)
        .padding(.horizontal, 28)
        .textSelection(.enabled)
    }
}
