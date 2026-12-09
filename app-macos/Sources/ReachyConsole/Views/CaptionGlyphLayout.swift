import AppKit
import CoreText

final class CaptionGlyphLayout {
    nonisolated struct Request: Hashable {
        let text: String
        let han: String?
        let latin: String?
        let pointSize: CGFloat
        let size: CGSize
        let lines: Int
        let minimumScale: CGFloat
        let medium: Bool
    }

    struct Glyph {
        let run: CTRun
        let index: Int
        let runPosition: CGPoint
        let origin: CGPoint
        let path: CGPath?
        let cluster: Int
    }

    private nonisolated final class Key: NSObject {
        let request: Request
        init(_ request: Request) { self.request = request }
        override var hash: Int { request.hashValue }
        override func isEqual(_ object: Any?) -> Bool { request == (object as? Key)?.request }
    }

    private static let cache: NSCache<Key, CaptionGlyphLayout> = {
        let storage = NSCache<Key, CaptionGlyphLayout>()
        storage.countLimit = 16
        return storage
    }()

    let glyphs: [Glyph]
    let count: Int
    let pointSize: CGFloat

    static func resolve(_ request: Request) -> CaptionGlyphLayout {
        let key = Key(request)
        if let existing = cache.object(forKey: key) { return existing }
        let layout = CaptionGlyphLayout(request)
        cache.setObject(layout, forKey: key)
        return layout
    }

    private init(_ request: Request) {
        let width = max(1, request.size.width + 0.75)
        var lines = Self.lines(request, width: width, size: request.pointSize)
        let height = lines.reduce(0) { $0 + $1.height }
        let fit = min(1, max(request.minimumScale, (request.size.height + 0.5) / max(1, height)))
        pointSize = request.pointSize * fit
        if fit < 0.99 { lines = Self.lines(request, width: width, size: pointSize) }
        var top = (request.size.height + lines.reduce(0) { $0 + $1.height }) / 2
        var shaped: [Glyph] = []
        var clusterCount = 0
        for line in lines {
            let x = (request.size.width - line.width) / 2
            let y = top - line.ascent
            clusterCount += Self.appendGlyphs(in: line.line, x: x, y: y, first: clusterCount, to: &shaped)
            top -= line.height
        }
        glyphs = shaped
        count = clusterCount
    }

    private struct Line {
        let line: CTLine
        let width: CGFloat
        let ascent: CGFloat
        let height: CGFloat

        init(_ line: CTLine) {
            var ascent: CGFloat = 0, descent: CGFloat = 0, leading: CGFloat = 0
            let width = CTLineGetTypographicBounds(line, &ascent, &descent, &leading)
            self.line = line
            self.width = max(0, width - CTLineGetTrailingWhitespaceWidth(line))
            self.ascent = ascent
            height = ascent + descent + max(0, leading)
        }
    }

    private static func lines(_ request: Request, width: CGFloat, size: CGFloat) -> [Line] {
        let system = NSFont.systemFont(ofSize: size, weight: request.medium ? .medium : .regular)
        let han = request.han.flatMap { NSFont(name: $0, size: size) } ?? system
        let latin = request.latin.flatMap { NSFont(name: $0, size: size) } ?? system
        let string = NSMutableAttributedString()
        for (text, script) in DialogueTypeface.runs(request.text) {
            let font = switch script { case .han: han; case .latin: latin; case .system: system }
            string.append(NSAttributedString(string: text, attributes: [.font: font, .foregroundColor: NSColor.white]))
        }
        let typesetter = CTTypesetterCreateWithAttributedString(string)
        var cursor = 0
        var lines: [Line] = []
        for row in 0..<request.lines where cursor < string.length {
            let count = CTTypesetterSuggestLineBreak(typesetter, cursor, width)
            guard count > 0 else { break }
            if row == request.lines - 1, cursor + count < string.length {
                let rest = string.attributedSubstring(from: NSRange(location: cursor, length: string.length - cursor))
                let dots = CTLineCreateWithAttributedString(NSAttributedString(string: "…", attributes: string.attributes(at: cursor, effectiveRange: nil)))
                lines.append(Line(CTLineCreateTruncatedLine(CTLineCreateWithAttributedString(rest), width, .end, dots) ?? dots))
            } else {
                lines.append(Line(CTTypesetterCreateLine(typesetter, CFRange(location: cursor, length: count))))
            }
            cursor += count
        }
        return lines
    }

    private static func appendGlyphs(in line: CTLine, x: CGFloat, y: CGFloat,
                                     first: Int, to shaped: inout [Glyph]) -> Int {
        var clusters: [CFIndex: Int] = [:]
        for run in CTLineGetGlyphRuns(line) as! [CTRun] {
            let count = CTRunGetGlyphCount(run)
            guard count > 0, let runFont = (CTRunGetAttributes(run) as NSDictionary)[kCTFontAttributeName] else { continue }
            // Shaped runs contain the actual fallback CTFont, not just the requested face.
            let font = runFont as! CTFont
            let all = CFRange(location: 0, length: count)
            var ids = Array(repeating: CGGlyph(), count: count)
            var positions = Array(repeating: CGPoint.zero, count: count)
            var indices = Array(repeating: CFIndex(), count: count)
            CTRunGetGlyphs(run, all, &ids)
            CTRunGetPositions(run, all, &positions)
            CTRunGetStringIndices(run, all, &indices)
            for index in 0..<count {
                let position = positions[index]
                let cluster = clusters[indices[index]] ?? (first + clusters.count)
                clusters[indices[index]] = cluster
                shaped.append(Glyph(run: run, index: index, runPosition: position,
                                    origin: CGPoint(x: x + position.x, y: y + position.y),
                                    path: CTFontCreatePathForGlyph(font, ids[index], nil), cluster: cluster))
            }
        }
        return clusters.count
    }
}
