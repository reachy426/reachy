import Foundation
import Security

/// 密钥只进 macOS 钥匙串；打开 App 时作为环境变量注入后端进程。
enum Keychain {
    static let service = "console.reachy.mini"
    static let keys = ["DEEPSEEK_API_KEY", "OPENAI_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY",
                       "VLM_API_KEY", "SPOTIFY_CLIENT_ID", "DASHSCOPE_API_KEY"]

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

    @discardableResult
    static func save(_ value: String, for account: String) -> Bool {
        let base: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                   kSecAttrService as String: service,
                                   kSecAttrAccount as String: account]
        SecItemDelete(base as CFDictionary)
        guard !value.isEmpty else { return true }
        var query = base
        query[kSecValueData as String] = Data(value.utf8)
        query[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        return SecItemAdd(query as CFDictionary, nil) == errSecSuccess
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
