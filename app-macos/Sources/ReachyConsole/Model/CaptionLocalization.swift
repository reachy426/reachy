import Foundation

extension Locale {
    func caption(_ key: String) -> String {
        guard language.languageCode?.identifier != "zh" else { return key }
        return ConsoleAssets.bundle.localizedString(forKey: key, value: ui(key), table: "CaptionEffects")
    }
}
