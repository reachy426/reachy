import Foundation

extension Locale {
    func ui(_ key: String) -> String {
        guard language.languageCode?.identifier != "zh" else { return key }
        return ConsoleAssets.bundle.localizedString(forKey: key, value: key, table: "English")
    }

    func message(_ message: ConsoleMessage) -> String {
        let pieces = ui(message.key).components(separatedBy: "%@")
        guard pieces.count == message.values.count + 1 else { return message.key }
        return zip(pieces, message.values).map(+).joined() + (pieces.last ?? "")
    }
}

struct ConsoleMessage: ExpressibleByStringInterpolation {
    struct StringInterpolation: StringInterpolationProtocol {
        var key = ""
        var values: [String] = []

        init(literalCapacity: Int, interpolationCount: Int) {
            key.reserveCapacity(literalCapacity)
            values.reserveCapacity(interpolationCount)
        }

        mutating func appendLiteral(_ literal: String) { key += literal }
        mutating func appendInterpolation<T>(_ value: T) {
            key += "%@"
            values.append(String(describing: value))
        }
    }

    let key: String
    let values: [String]

    init(stringLiteral value: String) { key = value; values = [] }
    init(stringInterpolation: StringInterpolation) {
        key = stringInterpolation.key
        values = stringInterpolation.values
    }
}
