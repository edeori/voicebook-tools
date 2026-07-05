import Foundation
import Testing
@testable import voicebook_tools

@Test func loudnessDefaultsMatchAdobeScreenshot() async throws {
    let settings = LoudnessSettings.auditionDefault
    #expect(settings.targetLUFS == -21.0)
    #expect(settings.toleranceLU == 0.5)
    #expect(settings.maxTruePeakDBTP == -3.0)
    #expect(settings.useTruePeakLimiting)
    #expect(settings.lookAheadMilliseconds == 12)
    #expect(settings.releaseMilliseconds == 200)
}

@Test func ffmpegArgumentsIncludeTitleMetadataAndLoudnorm() async throws {
    let processor = AudioProcessor()
    let item = AudioItem(sourceURL: URL(fileURLWithPath: "/tmp/source.wav"))
    var renamed = item
    renamed.outputIndex = "01"
    renamed.outputName = "Renamed File"
    let measurement = LoudnormMeasurement(
        inputIntegrated: "-30.0",
        inputLRA: "5.0",
        inputTP: "-6.0",
        inputThreshold: "-40.0",
        targetOffset: "9.0"
    )

    let args = processor.ffmpegArguments(
        for: renamed,
        inputURL: URL(fileURLWithPath: "/tmp/source.wav"),
        settings: .auditionDefault,
        exportSettings: .default,
        measurement: measurement,
        outputURL: URL(fileURLWithPath: "/tmp/Renamed File.wav")
    )

    #expect(args.contains("-metadata"))
    #expect(args.contains("title=01_Renamed_File"))
    let filter = args[args.firstIndex(of: "-af")! + 1]
    #expect(filter.contains("loudnorm=I="))
    #expect(filter.contains("alimiter=limit="))
}

@Test func exportedLabelIncludesEditableIndexPrefix() async throws {
    var item = AudioItem(sourceURL: URL(fileURLWithPath: "/tmp/source.wav"))
    item.outputIndex = "07"
    item.outputName = "Előszó és próba"

    #expect(item.exportedLabel == "07_Eloszo_es_proba")
}

@Test func mp3ExportArgumentsIncludeBitrateAndMonoChannelCount() async throws {
    let processor = AudioProcessor()
    let item = AudioItem(sourceURL: URL(fileURLWithPath: "/tmp/source.wav"))
    let exportSettings = ExportSettings(format: .mp3, bitrateKbps: 64, channelMode: .mono)

    let args = processor.ffmpegArguments(
        for: item,
        inputURL: URL(fileURLWithPath: "/tmp/source.wav"),
        settings: .auditionDefault,
        exportSettings: exportSettings,
        measurement: LoudnormMeasurement(
            inputIntegrated: "-30.0",
            inputLRA: "5.0",
            inputTP: "-6.0",
            inputThreshold: "-40.0",
            targetOffset: "9.0"
        ),
        outputURL: URL(fileURLWithPath: "/tmp/output.mp3")
    )

    #expect(args.contains("libmp3lame"))
    #expect(args.contains("64k"))
    #expect(args.contains("-ac"))
    #expect(args.contains("1"))
    let filter = args[args.firstIndex(of: "-af")! + 1]
    #expect(filter.contains("dual_mono=false"))
}

@Test func exportDefaultsAreMp3Mono64kbps() async throws {
    let exportSettings = ExportSettings.default

    #expect(exportSettings.format == .mp3)
    #expect(exportSettings.bitrateKbps == 64)
    #expect(exportSettings.channelMode == .mono)
}

@Test func presetStoresExportSettings() async throws {
    let preset = LoudnessPreset(
        name: "Podcast",
        settings: .auditionDefault,
        exportSettings: ExportSettings(format: .mp3, bitrateKbps: 64, channelMode: .mono)
    )

    #expect(preset.exportSettings.format == .mp3)
    #expect(preset.exportSettings.bitrateKbps == 64)
    #expect(preset.exportSettings.channelMode == .mono)
}

@Test func analyzerBuildsWholeFileLoudnessCommand() async throws {
    let analyzer = AudioAnalyzer()
    let args = analyzer.loudnormMeasurementArguments(
        for: URL(fileURLWithPath: "/tmp/source.wav"),
        targetLUFS: -21,
        targetTruePeak: -3
    )

    #expect(args.contains("/tmp/source.wav"))
    #expect(args.contains("-af"))
    #expect(args.contains(where: { $0.contains("print_format=json") }))
    #expect(args.suffix(2).elementsEqual(["null", "-"]))
}

@Test func analyzerTimeoutScalesForLongFiles() async throws {
    let analyzer = AudioAnalyzer()

    #expect(analyzer.measurementTimeout(forDuration: 10) == 60)
    #expect(analyzer.measurementTimeout(forDuration: 60 * 40) == 230)
    #expect(analyzer.measurementTimeout(forDuration: 60 * 60 * 4) == 900)
}

@Test func exportTimeoutScalesForLongFiles() async throws {
    let processor = AudioProcessor()

    #expect(processor.exportTimeout(forDuration: 30) == 300)
    #expect(processor.exportTimeout(forDuration: 60 * 40) == 3600)
    #expect(processor.exportTimeout(forDuration: 60 * 60 * 3) == 7200)
}

@Test func exportProgressFractionMatchesCurrentItem() async throws {
    let progress = ExportProgress(
        currentIndex: 2,
        totalCount: 4,
        currentFileName: "voice.wav",
        phase: "Normalizing and exporting"
    )

    #expect(progress.fractionCompleted == 0.5)
    #expect(progress.detailText.contains("2/4"))
    #expect(progress.detailText.contains("voice.wav"))
}

@Test func measurementWithinToleranceSkipsLoudnormButKeepsLimiter() async throws {
    let processor = AudioProcessor()
    let item = AudioItem(sourceURL: URL(fileURLWithPath: "/tmp/source.wav"))
    let measurement = LoudnormMeasurement(
        inputIntegrated: "-21.2",
        inputLRA: "4.0",
        inputTP: "-5.0",
        inputThreshold: "-31.0",
        targetOffset: "0.2"
    )

    let args = processor.ffmpegArguments(
        for: item,
        inputURL: URL(fileURLWithPath: "/tmp/source.wav"),
        settings: .auditionDefault,
        exportSettings: .default,
        measurement: measurement,
        outputURL: URL(fileURLWithPath: "/tmp/output.mp3")
    )

    let filter = args[args.firstIndex(of: "-af")! + 1]
    #expect(!filter.contains("loudnorm"))
    #expect(filter.contains("alimiter"))
}

@Test func stagingPolicySkipsExfatButStagesFatAndNtfs() async throws {
    #expect(!LocalFileStager.shouldStagePath("/Volumes/EXFAT/song.wav", fileSystemName: "exfat"))
    #expect(LocalFileStager.shouldStagePath("/Volumes/FAT32/song.wav", fileSystemName: "msdos"))
    #expect(LocalFileStager.shouldStagePath("/Volumes/NTFS/song.wav", fileSystemName: "ntfs"))
    #expect(!LocalFileStager.shouldStagePath("/Volumes/MacDisk/song.wav", fileSystemName: "apfs"))
    #expect(!LocalFileStager.shouldStagePath("/tmp/song.wav", fileSystemName: "apfs"))
}
