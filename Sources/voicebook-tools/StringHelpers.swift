import Foundation

extension String {
    var nilIfEmpty: String? {
        isEmpty ? nil : self
    }

    var filenameSlug: String {
        let latin = folding(options: [.diacriticInsensitive, .widthInsensitive], locale: .current)
        let ascii = latin.applyingTransform(.toLatin, reverse: false) ?? latin
        let cleaned = ascii.replacingOccurrences(
            of: "[^A-Za-z0-9]+",
            with: "_",
            options: .regularExpression
        )
        let collapsed = cleaned.replacingOccurrences(
            of: "_+",
            with: "_",
            options: .regularExpression
        )
        return collapsed.trimmingCharacters(in: CharacterSet(charactersIn: "_"))
    }
}
