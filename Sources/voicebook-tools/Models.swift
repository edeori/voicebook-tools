import Foundation

struct AudioItem: Identifiable, Codable, Equatable {
    var id: UUID
    var sourcePath: String
    var displayName: String
    var outputIndex: String
    var outputName: String
    var titleOverride: String?
    var hasCustomOutputIndex: Bool
    var analysis: AudioAnalysis?
    var analysisIssue: String?

    init(id: UUID = UUID(), sourceURL: URL) {
        self.id = id
        self.sourcePath = sourceURL.path
        self.displayName = sourceURL.lastPathComponent
        self.outputIndex = ""
        self.outputName = sourceURL.deletingPathExtension().lastPathComponent
        self.hasCustomOutputIndex = false
        self.analysis = nil
        self.analysisIssue = nil
    }

    var sourceURL: URL {
        URL(fileURLWithPath: sourcePath)
    }

    var fileExtension: String {
        sourceURL.pathExtension
    }

    var defaultTitle: String {
        if let sourceTitle = analysis?.sourceTitle?.trimmingCharacters(in: .whitespacesAndNewlines).nilIfEmpty {
            return sourceTitle
        }
        let name = outputName.trimmingCharacters(in: .whitespacesAndNewlines)
        return (name.nilIfEmpty ?? sourceURL.deletingPathExtension().lastPathComponent)
            .replacingOccurrences(of: "_", with: " ")
    }

    var embeddedTitle: String {
        titleOverride?.trimmingCharacters(in: .whitespacesAndNewlines).nilIfEmpty ?? defaultTitle
    }

    var exportedLabel: String {
        let trimmedIndex = outputIndex.trimmingCharacters(in: .whitespacesAndNewlines)
        let trimmedName = outputName.trimmingCharacters(in: .whitespacesAndNewlines).filenameSlug

        if trimmedIndex.isEmpty || trimmedName.hasPrefix(trimmedIndex + "_") {
            return trimmedName
        }

        if trimmedName.isEmpty {
            return trimmedIndex
        }

        return "\(trimmedIndex)_\(trimmedName)"
    }
}

struct AudioAnalysis: Codable, Equatable {
    var durationSeconds: Double
    var sampleRate: Int
    var channels: Int
    var bitrate: Int?
    var codec: String
    var integratedLUFS: Double?
    var truePeakDBTP: Double?
    var loudnessRangeLU: Double?
    var thresholdDB: Double?
    var targetOffsetDB: Double?
    var sourceModifiedAt: Date? = nil
    var sourceTitle: String? = nil

    /// JSON roundtrips can lose sub-second precision, so compare with a tolerance.
    static func isSameSourceVersion(_ lhs: Date?, _ rhs: Date?) -> Bool {
        guard let lhs, let rhs else { return false }
        return abs(lhs.timeIntervalSince(rhs)) < 1
    }

    var durationText: String {
        let totalSeconds = Int(durationSeconds.rounded())
        let minutes = totalSeconds / 60
        let seconds = totalSeconds % 60
        return String(format: "%d:%02d", minutes, seconds)
    }

    var sampleRateText: String {
        "\(sampleRate) Hz"
    }

    var channelText: String {
        channels == 1 ? "Mono" : "\(channels) ch"
    }

    var bitrateText: String {
        guard let bitrate else { return "Unknown" }
        return "\(bitrate / 1000) kbps"
    }

    var integratedLUFSText: String {
        guard let integratedLUFS else { return "N/A" }
        return String(format: "%.1f LUFS", integratedLUFS)
    }

    var truePeakText: String {
        guard let truePeakDBTP else { return "N/A" }
        return String(format: "%.1f dBTP", truePeakDBTP)
    }

    var compactSummary: String {
        [
            codec.uppercased(),
            durationText,
            sampleRateText,
            channelText,
            "LUFS \(integratedLUFSText)",
            "TP \(truePeakText)"
        ].joined(separator: " • ")
    }

    var loudnessMeasurement: LoudnormMeasurement? {
        guard
            let integratedLUFS,
            let truePeakDBTP
        else {
            return nil
        }

        let inputLRA = loudnessRangeLU.map { String($0) }
        let inputThreshold = thresholdDB.map { String($0) }
        let targetOffset = targetOffsetDB.map { String($0) }

        return LoudnormMeasurement(
            inputIntegrated: String(integratedLUFS),
            inputLRA: inputLRA,
            inputTP: String(truePeakDBTP),
            inputThreshold: inputThreshold,
            targetOffset: targetOffset
        )
    }
}

enum ExportFormat: String, Codable, CaseIterable, Identifiable {
    case sameAsSource = "Same as Source"
    case mp3 = "MP3"
    case wav = "WAV"

    var id: String { rawValue }

    var fileExtension: String? {
        switch self {
        case .sameAsSource:
            return nil
        case .mp3:
            return "mp3"
        case .wav:
            return "wav"
        }
    }
}

enum ChannelMode: String, Codable, CaseIterable, Identifiable {
    case mono = "Mono"
    case stereo = "Stereo"

    var id: String { rawValue }

    var channelCount: Int {
        switch self {
        case .mono:
            return 1
        case .stereo:
            return 2
        }
    }
}

struct ExportSettings: Codable, Equatable {
    var format: ExportFormat
    var bitrateKbps: Int
    var channelMode: ChannelMode

    static let `default` = ExportSettings(
        format: .mp3,
        bitrateKbps: 64,
        channelMode: .mono
    )
}

enum LoudnessStandard: String, Codable, CaseIterable, Identifiable {
    case ituBS17703 = "ITU-R BS.1770-3 Loudness"

    var id: String { rawValue }
}

struct LoudnessSettings: Codable, Equatable {
    var standard: LoudnessStandard
    var targetLUFS: Double
    var toleranceLU: Double
    var maxTruePeakDBTP: Double
    var useTruePeakLimiting: Bool
    var lookAheadMilliseconds: Int
    var releaseMilliseconds: Int

    static let auditionDefault = LoudnessSettings(
        standard: .ituBS17703,
        targetLUFS: -21.0,
        toleranceLU: 0.5,
        maxTruePeakDBTP: -3.0,
        useTruePeakLimiting: true,
        lookAheadMilliseconds: 12,
        releaseMilliseconds: 200
    )
}

struct LoudnessPreset: Identifiable, Codable, Equatable {
    var id: UUID
    var name: String
    var settings: LoudnessSettings
    var exportSettings: ExportSettings

    init(id: UUID = UUID(), name: String, settings: LoudnessSettings, exportSettings: ExportSettings) {
        self.id = id
        self.name = name
        self.settings = settings
        self.exportSettings = exportSettings
    }

    init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(UUID.self, forKey: .id)
        name = try container.decode(String.self, forKey: .name)
        settings = try container.decode(LoudnessSettings.self, forKey: .settings)
        exportSettings = try container.decodeIfPresent(ExportSettings.self, forKey: .exportSettings) ?? .default
    }
}

struct ProjectDocument: Codable, Equatable {
    var name: String
    var audioItems: [AudioItem]
    var settings: LoudnessSettings
    var exportSettings: ExportSettings
    var selectedPresetID: UUID?
    var savedAt: Date
}

enum ProcessingState: Equatable {
    case idle
    case running
    case completed
    case cancelled
    case failed(String)

    var isRunning: Bool {
        if case .running = self {
            return true
        }
        return false
    }

    var statusText: String {
        switch self {
        case .idle:
            return "Ready"
        case .running:
            return "Processing"
        case .completed:
            return "Finished"
        case .cancelled:
            return "Cancelled"
        case .failed(let message):
            return "Failed: \(message)"
        }
    }
}

struct ExportFileFailure: Identifiable, Equatable, Sendable {
    let id: UUID
    let fileName: String
    let message: String
}

struct ExportSummary: Equatable, Sendable {
    var exportedCount: Int
    var failures: [ExportFileFailure]
}

struct ExportProgress: Equatable {
    var completedCount: Int
    var totalCount: Int
    var activeFileNames: [String]
    var phase: String
    /// Sum of the in-flight files' partial progress (0..1 each).
    var activeFraction: Double = 0

    var fractionCompleted: Double {
        guard totalCount > 0 else { return 0 }
        return min(1, (Double(completedCount) + activeFraction) / Double(totalCount))
    }

    var countText: String {
        "\(completedCount)/\(totalCount)"
    }

    var currentFileName: String {
        activeFileNames.joined(separator: ", ")
    }

    var detailText: String {
        "\(countText) - \(phase): \(currentFileName)"
    }
}

struct AnalysisProgress: Equatable {
    var currentIndex: Int
    var totalCount: Int
    var currentFileName: String
    var phase: String

    var fractionCompleted: Double {
        guard totalCount > 0 else { return 0 }
        return Double(currentIndex) / Double(totalCount)
    }

    var detailText: String {
        "\(currentIndex)/\(totalCount) - \(phase): \(currentFileName)"
    }
}
