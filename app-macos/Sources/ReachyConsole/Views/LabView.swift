import SwiftUI

struct LabView: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    @State private var seconds = 60.0
    @State private var audioPath = ""
    @State private var manifest = ""
    @State private var engine = "adtof"

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                parametersCard
                ForEach(model.labs) { lab in
                    labCard(lab)
                }
            }
            .padding(16)
        }
        .task { await model.refreshLabs() }
    }

    private var parametersCard: some View {
        Card(title: locale.ui("常用参数"), subtitle: locale.ui("只对需要它的实验生效；路径请写绝对路径")) {
            HStack(spacing: 10) {
                Text(locale.ui("浸泡/视觉秒数")).consoleFont(12)
                TextField("60", value: $seconds, format: .number)
                    .frame(width: 70).textFieldStyle(.roundedBorder)
                Text(locale.ui("录音 WAV")).consoleFont(12)
                TextField("/path/clip_16k.wav", text: $audioPath)
                    .textFieldStyle(.roundedBorder).frame(maxWidth: 260)
                Text(locale.ui("语料清单")).consoleFont(12)
                TextField("/path/corpus.jsonl", text: $manifest)
                    .textFieldStyle(.roundedBorder).frame(maxWidth: 220)
                Text(locale.ui("鼓件引擎")).consoleFont(12)
                Picker("", selection: $engine) {
                    ForEach(["adtof", "v2", "legacy", "rt"], id: \.self) { Text($0).tag($0) }
                }.labelsHidden().frame(width: 100)
                Spacer()
            }
        }
    }

    private func labCard(_ lab: LabInfo) -> some View {
        Card(title: locale.ui(lab.title), subtitle: locale.ui(lab.desc)) {
            HStack(spacing: 10) {
                Button(lab.running ? locale.ui("运行中…") : locale.ui("运行")) {
                    Task { await model.runLab(lab.id, params: params(lab.id)) }
                }
                .buttonStyle(.borderedProminent)
                .disabled(lab.running || lab.blocked?.nonEmpty != nil)

                Button(locale.ui("取消")) { Task { await model.cancelLab(lab.id) } }
                    .disabled(!lab.running)

                if let blocked = lab.blocked?.nonEmpty {
                    Text(blocked).consoleFont(12).foregroundStyle(.orange)
                }
                if lab.long {
                    Label(locale.ui("长任务"), systemImage: "clock").consoleFont(12).foregroundStyle(.secondary)
                }
                Spacer()
            }
            let lines = model.labLines[lab.id] ?? []
            if !lines.isEmpty {
                ScrollView {
                    Text(lines.suffix(120).joined(separator: "\n"))
                        .consoleFont(12).monospacedDigit()
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(8)
                }
                .frame(maxHeight: 200)
                .background(.black.opacity(0.18), in: RoundedRectangle(cornerRadius: 8))
            }
        }
    }

    private func params(_ id: String) -> [String: Any] {
        switch id {
        case "vision": ["seconds": seconds]
        case "soak": ["seconds": seconds]
        case "bench_voice": ["audio": audioPath, "mode": "local", "llmMode": "local", "runs": 3]
        case "bench_stt": ["manifest": manifest, "engine": "both"]
        case "drum_eval": ["engine": engine, "genre": "pop"]
        case "vad": audioPath.isEmpty ? [:] : ["wav": audioPath]
        default: [:]
        }
    }
}
