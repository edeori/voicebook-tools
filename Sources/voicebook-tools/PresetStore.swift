import Foundation

final class PresetStore {
    private let encoder = JSONEncoder()
    private let decoder = JSONDecoder()

    private var presetsURL: URL {
        let baseURL = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
        let directory = baseURL.appendingPathComponent("VoicebookTools", isDirectory: true)
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        return directory.appendingPathComponent("loudness-presets.json")
    }

    func load() -> [LoudnessPreset] {
        guard
            let data = try? Data(contentsOf: presetsURL),
            let presets = try? decoder.decode([LoudnessPreset].self, from: data)
        else {
            return []
        }
        return presets
    }

    func save(_ presets: [LoudnessPreset]) throws {
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(presets)
        try data.write(to: presetsURL, options: .atomic)
    }
}
