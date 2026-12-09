import Foundation
import Security

/// 密钥只进 macOS 钥匙串；打开 App 时作为环境变量注入后端进程。
enum Keychain {
    static let service = serviceName(bundleIdentifier: Bundle.main.bundleIdentifier)
    static let keys = ["DEEPSEEK_API_KEY", "OPENAI_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY",
                       "VLM_API_KEY", "SPOTIFY_CLIENT_ID", "DASHSCOPE_API_KEY",
                       "FISH_AUDIO_API_KEY", "SEED_TTS_API_KEY"]

    static func serviceName(bundleIdentifier: String?) -> String {
        bundleIdentifier.flatMap { $0.isEmpty ? nil : $0 } ?? "console.reachy.mini"
    }

    static func load(_ account: String) -> String {
        var query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                    kSecAttrService as String: service,
                                    kSecAttrAccount as String: account,
                                    kSecReturnData as String: true,
                                    kSecMatchLimit as String: kSecMatchLimitOne]
        query[kSecAttrSynchronizable as String] = kCFBooleanFalse as Any
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data,
              let text = String(data: data, encoding: .utf8) else { return "" }
        return text
    }

    static func save(_ value: String, for account: String,
                     update: (CFDictionary, CFDictionary) -> OSStatus = SecItemUpdate,
                     add: (CFDictionary) -> OSStatus = { SecItemAdd($0, nil) },
                     delete: (CFDictionary) -> OSStatus = SecItemDelete) -> OSStatus {
        let base: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                   kSecAttrService as String: service,
                                   kSecAttrAccount as String: account,
                                   kSecAttrSynchronizable as String: false]
        let match = base as CFDictionary
        if value.isEmpty {
            let status = delete(match)
            return status == errSecItemNotFound ? errSecSuccess : status
        }
        let data = Data(value.utf8)
        let replacement = [kSecValueData as String: data] as CFDictionary
        let status = update(match, replacement)
        guard status == errSecItemNotFound else { return status }
        var entry = base
        entry[kSecValueData as String] = data
        entry[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        let added = add(entry as CFDictionary)
        // Another writer may have created the record after the first update.
        return added == errSecDuplicateItem ? update(match, replacement) : added
    }

    static func all() -> [String: String] {
        var rows: [String: String] = [:]
        for key in keys {
            let value = load(key)
            if !value.isEmpty { rows[key] = value }
        }
        return rows
    }
}
