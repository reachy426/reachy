import Foundation

/// 协议里的异构 JSON（设置值、曲风预设参数、事件载荷）。
nonisolated enum JSONValue: Codable, Sendable, Hashable {
    case string(String)
    case number(Double)
    case bool(Bool)
    case array([JSONValue])
    case object([String: JSONValue])
    case null

    init(from decoder: any Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
        } else if let value = try? container.decode(Bool.self) {
            self = .bool(value)
        } else if let value = try? container.decode(Double.self) {
            self = .number(value)
        } else if let value = try? container.decode(String.self) {
            self = .string(value)
        } else if let value = try? container.decode([JSONValue].self) {
            self = .array(value)
        } else {
            self = .object(try container.decode([String: JSONValue].self))
        }
    }

    func encode(to encoder: any Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .string(let value): try container.encode(value)
        case .number(let value):
            value == value.rounded() && abs(value) < 1e15
                ? try container.encode(Int(value)) : try container.encode(value)
        case .bool(let value): try container.encode(value)
        case .array(let value): try container.encode(value)
        case .object(let value): try container.encode(value)
        case .null: try container.encodeNil()
        }
    }

    var string: String? {
        switch self {
        case .string(let value): value
        case .number(let value): value == value.rounded() ? String(Int(value)) : String(value)
        case .bool(let value): value ? "1" : "0"
        default: nil
        }
    }

    var double: Double? {
        switch self {
        case .number(let value): value
        case .string(let value): Double(value)
        case .bool(let value): value ? 1 : 0
        default: nil
        }
    }

    var items: [JSONValue]? {
        if case .array(let rows) = self { return rows }
        return nil
    }

    var fields: [String: JSONValue]? {
        if case .object(let rows) = self { return rows }
        return nil
    }

    var bool: Bool? {
        switch self {
        case .bool(let value): value
        case .number(let value): value != 0
        case .string(let value): ["1", "true", "yes", "on"].contains(value.lowercased())
        default: nil
        }
    }

    var display: String {
        switch self {
        case .null: ""
        case .array(let rows): rows.map(\.display).joined(separator: ",")
        case .object(let rows):
            rows.keys.sorted().map { "\($0)=\(rows[$0]?.display ?? "")" }.joined(separator: " ")
        case .string(let value): value
        case .number(let value): value == value.rounded() ? String(Int(value)) : String(format: "%.2f", value)
        case .bool(let value): value ? "开" : "关"
        }
    }
}
