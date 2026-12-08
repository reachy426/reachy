import AppKit
import SwiftUI

struct InstalledFontPicker: View {
    struct Face: Identifiable {
        let id: String
        let name: String

        static func installed() -> [Self] {
            Set(NSFontManager.shared.availableFonts).map { id in
                Self(id: id, name: NSFont(name: id, size: NSFont.systemFontSize)?.displayName ?? id)
            }.sorted { first, second in
                let order = first.name.localizedStandardCompare(second.name)
                return order == .orderedSame ? first.id < second.id : order == .orderedAscending
            }
        }

        func matches(_ query: String) -> Bool {
            query.isEmpty || name.localizedStandardContains(query) || id.localizedStandardContains(query)
        }
    }

    let title: String
    @Binding var selection: String?
    @Environment(\.locale) private var locale
    @State private var presented = false
    @State private var query = ""
    @State private var faces: [Face] = []
    @FocusState private var searching: Bool

    var body: some View {
        let value = selectionTitle
        LabeledContent(locale.ui(title)) {
            Button {
                faces = Face.installed()
                query = ""
                presented = true
            } label: {
                HStack(spacing: 6) {
                    Text(value).lineLimit(1)
                    Image(systemName: "chevron.up.chevron.down").accessibilityHidden(true)
                }
            }
            .accessibilityLabel(locale.ui(title))
            .accessibilityValue(value)
            .help(value)
            .popover(isPresented: $presented, arrowEdge: .bottom) { options }
        }
    }

    private var selectionTitle: String {
        guard let selection else { return locale.ui("跟随系统") }
        guard let font = NSFont(name: selection, size: NSFont.systemFontSize) else {
            return locale.message("字体不可用：\(selection)")
        }
        return font.displayName ?? selection
    }

    private var options: some View {
        let search = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let matches = faces.filter { $0.matches(search) }
        return VStack(alignment: .leading, spacing: 8) {
            TextField(locale.ui("搜索已安装的字体"), text: $query)
                .textFieldStyle(.roundedBorder)
                .focused($searching)
                .onSubmit {
                    if matches.count == 1 { choose(matches[0].id) }
                }
            row(locale.ui("跟随系统"), id: nil)
            Divider()
            if matches.isEmpty {
                Text(locale.ui("找不到匹配的字体")).foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    LazyVStack(spacing: 2) {
                        ForEach(matches) { face in row(face.name, id: face.id).help(face.id) }
                    }
                }
            }
        }
        .padding(12)
        .frame(width: 320, height: 320)
        .defaultFocus($searching, true)
    }

    private func row(_ label: String, id: String?) -> some View {
        let selected = selection == id
        return Button { choose(id) } label: {
            HStack {
                Text(label)
                Spacer(minLength: 8)
                if selected { Image(systemName: "checkmark").accessibilityHidden(true) }
            }
            .padding(.vertical, 4)
            .padding(.horizontal, 6)
            .contentShape(Rectangle())
        }
        .buttonStyle(.borderless)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private func choose(_ id: String?) {
        selection = id
        presented = false
    }
}
