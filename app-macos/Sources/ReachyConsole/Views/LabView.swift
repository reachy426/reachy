import SwiftUI

struct LabView: View {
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
        Card(title: "常用参数", subtitle: "只对需要它的实验生效；路径请写绝对路径") {
            HStack(spacing: 10) {
                Text("浸泡/视觉秒数").font(.caption)
                TextField("60", value: $seconds, format: .number)
                    .frame(width: 70).textFieldStyle(.roundedBorder)
                Text("录音 WAV").font(.caption)
                TextField("/path/clip_16k.wav", text: $audioPath)
                    .textFieldStyle(.roundedBorder).frame(maxWidth: 260)
                Text("语料清单").font(.caption)
                TextField("/path/corpus.jsonl", text: $manifest)
                    .textFieldStyle(.roundedBorder).frame(maxWidth: 220)
                Text("鼓件引擎").font(.caption)
                Picker("", selection: $engine) {
                    ForEach(["adtof", "v2", "legacy", "rt"], id: \.self) { Text($0).tag($0) }
                }.labelsHidden().frame(width: 100)
                Spacer()
            }
        }
    }

    private func labCard(_ lab: LabInfo) -> some View {
        Card(title: lab.title, subtitle: lab.desc) {
            HStack(spacing: 10) {
                Button(lab.running ? "运行中…" : "运行") {
                    Task { await model.runLab(lab.id, params: params(lab.id)) }
                }
                .buttonStyle(.borderedProminent)
                .disabled(lab.running || lab.blocked?.nonEmpty != nil)

                Button("取消") { Task { await model.cancelLab(lab.id) } }
                    .disabled(!lab.running)

                if let blocked = lab.blocked?.nonEmpty {
                    Text(blocked).font(.caption).foregroundStyle(.orange)
                }
                if lab.long {
                    Label("长任务", systemImage: "clock").font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
            }
            let lines = model.labLines[lab.id] ?? []
            if !lines.isEmpty {
                ScrollView {
                    Text(lines.suffix(120).joined(separator: "\n"))
                        .font(.caption2.monospaced())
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
