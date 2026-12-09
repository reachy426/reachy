import CoreGraphics
import Foundation
import ImageIO

nonisolated enum AlbumCover {
    enum Source: Equatable, Sendable {
        case spotify(URL)
        case music(title: String, artist: String, album: String)

        init?(_ value: JSONValue?) {
            if let fields = value?.items?.compactMap(\.string), fields.count == 3, !fields[0].isEmpty {
                self = .music(title: fields[0], artist: fields[1], album: fields[2])
            } else if let url = AlbumCover.url(value?.string) {
                self = .spotify(url)
            } else { return nil }
        }

        func available(offline: Bool) -> Self? {
            if offline, case .spotify = self { return nil }
            return self
        }
    }

    @concurrent static func color(for source: Source) async -> UInt32? {
        switch source {
        case .spotify(let url): return await color(at: url)
        case .music(let title, let artist, let album): return musicColor(title: title, artist: artist, album: album)
        }
    }

    static func url(_ value: String?) -> URL? {
        guard let value, let url = URL(string: value), url.scheme == "https", url.host == "i.scdn.co",
              url.port == nil, url.user == nil, url.password == nil, url.path.hasPrefix("/image/") else { return nil }
        return url
    }

    private static func color(at url: URL) async -> UInt32? {
        let limit = 512 * 1024
        let session = URLSession(configuration: .ephemeral, delegate: NoRedirect(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        do {
            let (bytes, response) = try await session.bytes(for: URLRequest(url: url, timeoutInterval: 5))
            guard (response as? HTTPURLResponse)?.statusCode == 200,
                  response.expectedContentLength <= limit else { return nil }
            var data = Data()
            for try await byte in bytes {
                guard data.count < limit else { return nil }
                data.append(byte)
            }
            return dominant(in: data)
        } catch { return nil }
    }

    private static func musicColor(title: String, artist: String, album: String) -> UInt32? {
        let manager = FileManager.default
        let directory = manager.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        let file = directory.appendingPathComponent("art")
        do {
            try manager.createDirectory(at: directory, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
            defer { try? manager.removeItem(at: directory) }
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
            process.arguments = ["-e", musicScript, "--", file.path, title, artist, album]
            process.standardOutput = FileHandle.nullDevice
            process.standardError = FileHandle.nullDevice
            try process.run()
            process.waitUntilExit()
            guard process.terminationStatus == 0, !Task.isCancelled else { return nil }
            let handle = try FileHandle(forReadingFrom: file)
            defer { try? handle.close() }
            let limit = 8 * 1024 * 1024
            guard let data = try handle.read(upToCount: limit + 1), data.count <= limit else { return nil }
            return dominant(in: data)
        } catch { return nil }
    }

    private static let musicScript = """
        on run argv
            if application "Music" is not running then return
            with timeout of 4 seconds
                tell application "Music"
                    if player state is not playing then return
                    set checkedTrack to current track
                    if (name of checkedTrack as text) is not item 2 of argv then return
                    if (artist of checkedTrack as text) is not item 3 of argv then return
                    if (album of checkedTrack as text) is not item 4 of argv then return
                    set imageData to raw data of artwork 1 of checkedTrack
                end tell
            end timeout
            set targetFile to open for access (POSIX file (item 1 of argv)) with write permission
            try
                write imageData to targetFile
            end try
            close access targetFile
        end run
        """

    static func dominant(in data: Data) -> UInt32? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceThumbnailMaxPixelSize: 40,
              ] as CFDictionary), let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(data: nil, width: image.width, height: image.height, bitsPerComponent: 8,
                                      bytesPerRow: image.width * 4, space: space,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
              let pixels = context.data?.assumingMemoryBound(to: UInt8.self) else { return nil }
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        var clusters: [Int: (count: Int, r: Int, g: Int, b: Int)] = [:]
        for offset in stride(from: 0, to: image.width * image.height * 4, by: 4) where pixels[offset + 3] > 230 {
            let r = Int(pixels[offset]), g = Int(pixels[offset + 1]), b = Int(pixels[offset + 2])
            let key = ((r / 32) << 6) | ((g / 32) << 3) | (b / 32)
            let bin = clusters[key, default: (0, 0, 0, 0)]
            clusters[key] = (bin.count + 1, bin.r + r, bin.g + g, bin.b + b)
        }
        guard let best = clusters.values.max(by: { score($0) < score($1) }) else { return nil }
        return UInt32((best.r / best.count) << 16 | (best.g / best.count) << 8 | best.b / best.count)
    }

    private static func score(_ bin: (count: Int, r: Int, g: Int, b: Int)) -> Int {
        // Slightly prefer color over neutral margins without letting a tiny accent win.
        let high = max(bin.r, bin.g, bin.b), low = min(bin.r, bin.g, bin.b)
        return bin.count * 255 + (high - low)
    }

    private final class NoRedirect: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
            completionHandler(nil)
        }
    }
}
