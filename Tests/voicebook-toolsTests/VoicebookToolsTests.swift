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
        sourceSampleRate: 44100,
        outputURL: URL(fileURLWithPath: "/tmp/Renamed File.wav")
    )

    #expect(args.contains("-metadata"))
    #expect(args.contains("title=Renamed File"))
    let filter = args[args.firstIndex(of: "-af")! + 1]
    #expect(filter.contains("loudnorm=I="))
    #expect(filter.contains("alimiter=limit="))
}

@Test func loudnessCorrectionRestoresSourceSampleRate() async throws {
    let processor = AudioProcessor()
    let item = AudioItem(sourceURL: URL(fileURLWithPath: "/tmp/source.wav"))
    let measurement = LoudnormMeasurement(
        inputIntegrated: "-30.0",
        inputLRA: "5.0",
        inputTP: "-6.0",
        inputThreshold: "-40.0",
        targetOffset: "9.0"
    )

    let args = processor.ffmpegArguments(
        for: item,
        inputURL: URL(fileURLWithPath: "/tmp/source.wav"),
        settings: .auditionDefault,
        exportSettings: ExportSettings(format: .wav, bitrateKbps: 64, channelMode: .mono),
        measurement: measurement,
        sourceSampleRate: 48000,
        outputURL: URL(fileURLWithPath: "/tmp/output.wav")
    )

    let sampleRateIndex = try #require(args.firstIndex(of: "-ar"))
    #expect(args[sampleRateIndex + 1] == "48000")
}

@Test func outputSampleRateClampsToMp3SupportedRates() async throws {
    let processor = AudioProcessor()

    #expect(processor.outputSampleRate(sourceSampleRate: 44100, outputExtension: "mp3") == 44100)
    #expect(processor.outputSampleRate(sourceSampleRate: 96000, outputExtension: "mp3") == 48000)
    #expect(processor.outputSampleRate(sourceSampleRate: 192000, outputExtension: "mp3") == 48000)
    #expect(processor.outputSampleRate(sourceSampleRate: 96000, outputExtension: "wav") == 96000)
    #expect(processor.outputSampleRate(sourceSampleRate: nil, outputExtension: "mp3") == 44100)
    #expect(processor.outputSampleRate(sourceSampleRate: nil, outputExtension: "wav") == 44100)
}

@Test func loudnormRelaxesTruePeakCeilingWhenLimiterHandlesPeaks() async throws {
    let processor = AudioProcessor()
    let item = AudioItem(sourceURL: URL(fileURLWithPath: "/tmp/source.wav"))
    let measurement = LoudnormMeasurement(
        inputIntegrated: "-30.0",
        inputLRA: "5.0",
        inputTP: "-6.0",
        inputThreshold: "-40.0",
        targetOffset: "9.0"
    )

    var limiterOn = LoudnessSettings.auditionDefault
    limiterOn.useTruePeakLimiting = true
    let limiterOnArgs = processor.ffmpegArguments(
        for: item,
        inputURL: URL(fileURLWithPath: "/tmp/source.wav"),
        settings: limiterOn,
        exportSettings: .default,
        measurement: measurement,
        sourceSampleRate: 44100,
        outputURL: URL(fileURLWithPath: "/tmp/output.mp3")
    )
    let limiterOnFilter = limiterOnArgs[limiterOnArgs.firstIndex(of: "-af")! + 1]
    #expect(limiterOnFilter.contains(":TP=0.0:"))
    #expect(limiterOnFilter.contains("alimiter"))

    var limiterOff = LoudnessSettings.auditionDefault
    limiterOff.useTruePeakLimiting = false
    let limiterOffArgs = processor.ffmpegArguments(
        for: item,
        inputURL: URL(fileURLWithPath: "/tmp/source.wav"),
        settings: limiterOff,
        exportSettings: .default,
        measurement: measurement,
        sourceSampleRate: 44100,
        outputURL: URL(fileURLWithPath: "/tmp/output.mp3")
    )
    let limiterOffFilter = limiterOffArgs[limiterOffArgs.firstIndex(of: "-af")! + 1]
    #expect(limiterOffFilter.contains(":TP=-3.0:"))
    #expect(!limiterOffFilter.contains("alimiter"))
}

@Test func collidingOutputNamesGetUniqueSuffixes() async throws {
    let processor = AudioProcessor()
    var first = AudioItem(sourceURL: URL(fileURLWithPath: "/tmp/a.wav"))
    first.outputIndex = "01"
    first.outputName = "Chapter"
    var second = AudioItem(sourceURL: URL(fileURLWithPath: "/tmp/b.wav"))
    second.outputIndex = "01"
    second.outputName = "Chapter"
    var third = AudioItem(sourceURL: URL(fileURLWithPath: "/tmp/c.wav"))
    third.outputIndex = "01"
    third.outputName = "chapter"

    let request = ExportRequest(
        items: [first, second, third],
        settings: .auditionDefault,
        exportSettings: .default,
        outputDirectory: URL(fileURLWithPath: "/tmp/out", isDirectory: true)
    )

    let urls = processor.resolvedOutputURLs(for: request)
    #expect(urls.count == 3)
    #expect(urls[0].lastPathComponent == "01_Chapter.mp3")
    #expect(urls[1].lastPathComponent == "01_Chapter-2.mp3")
    #expect(Set(urls.map { $0.lastPathComponent.lowercased() }).count == 3)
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
        sourceSampleRate: 44100,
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

@Test func exportProgressCombinesCompletedAndActiveFractions() async throws {
    let progress = ExportProgress(
        completedCount: 2,
        totalCount: 4,
        activeFileNames: ["voice.wav"],
        phase: "Normalizing and exporting",
        activeFraction: 0.5
    )

    #expect(progress.fractionCompleted == 0.625)
    #expect(progress.countText == "2/4")
    #expect(progress.detailText.contains("2/4"))
    #expect(progress.detailText.contains("voice.wav"))
}

@Test func ffmpegProgressParserReadsLatestOutTime() async throws {
    let output = """
    frame=0
    out_time_us=1500000
    progress=continue
    out_time_us=4250000
    progress=continue
    """

    #expect(FFmpegProgress.latestOutTimeSeconds(from: output) == 4.25)
    #expect(FFmpegProgress.latestOutTimeSeconds(from: "out_time_us=N/A\n") == nil)
    #expect(FFmpegProgress.latestOutTimeSeconds(from: "") == nil)
}

@Test func staleAnalysisIsDetectedByModificationDate() async throws {
    let base = Date(timeIntervalSince1970: 1_700_000_000)

    #expect(AudioAnalysis.isSameSourceVersion(base, base.addingTimeInterval(0.0001)))
    #expect(!AudioAnalysis.isSameSourceVersion(base, base.addingTimeInterval(5)))
    #expect(!AudioAnalysis.isSameSourceVersion(nil, base))
    #expect(!AudioAnalysis.isSameSourceVersion(base, nil))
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
        sourceSampleRate: 44100,
        outputURL: URL(fileURLWithPath: "/tmp/output.mp3")
    )

    let filter = args[args.firstIndex(of: "-af")! + 1]
    #expect(!filter.contains("loudnorm"))
    #expect(filter.contains("alimiter"))
    #expect(!args.contains("-ar"))
}

@Test func stagingPolicySkipsExfatButStagesFatAndNtfs() async throws {
    #expect(!LocalFileStager.shouldStagePath("/Volumes/EXFAT/song.wav", fileSystemName: "exfat"))
    #expect(LocalFileStager.shouldStagePath("/Volumes/FAT32/song.wav", fileSystemName: "msdos"))
    #expect(LocalFileStager.shouldStagePath("/Volumes/NTFS/song.wav", fileSystemName: "ntfs"))
    #expect(!LocalFileStager.shouldStagePath("/Volumes/MacDisk/song.wav", fileSystemName: "apfs"))
    #expect(!LocalFileStager.shouldStagePath("/tmp/song.wav", fileSystemName: "apfs"))
}

@Test func titleAndFileNameAreIndependentAcrossProjectSaves() throws {
    var item = AudioItem(sourceURL: URL(fileURLWithPath: "/tmp/00_egy_erkezes.wav"))
    item.outputIndex = "00"
    #expect(item.exportedLabel == "00_egy_erkezes")
    let legacyData = try JSONEncoder().encode(item)
    #expect(try JSONDecoder().decode(AudioItem.self, from: legacyData).titleOverride == nil)
    item.titleOverride = "1. fejezet: Érkezés"
    var saved = try JSONDecoder().decode(AudioItem.self, from: JSONEncoder().encode(item))
    #expect(saved.exportedLabel == "00_egy_erkezes")
    saved.outputName = "Másik név"
    saved.outputIndex = "09"
    #expect(saved.embeddedTitle == "1. fejezet: Érkezés")
    #expect(saved.exportedLabel == "09_Masik_nev")
}

@Test func mp3ExportPreservesAndOverridesSourceTitle() async throws {
    guard let ffmpeg = try? ToolLocator.resolveTool(named: "ffmpeg"),
          (try? ToolLocator.resolveTool(named: "ffprobe")) != nil else { return }
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: dir) }
    let source = dir.appendingPathComponent("source.mp3")
    let generated = try await ToolProcessRunner.run(
        toolURL: ffmpeg, arguments: ["-v", "error", "-f", "lavfi", "-i", "sine=duration=4",
                                    "-metadata", "title=Eredeti cím", source.path], timeout: 20)
    try #require(generated.terminationStatus == 0)
    var first = AudioItem(sourceURL: source)
    first.outputIndex = "00"
    first.outputName = "egy_erkezes"
    first.titleOverride = "1. fejezet: Érkezés"
    var second = AudioItem(sourceURL: source)
    second.outputIndex = "01"
    second.outputName = "ketto_melyseg"
    let request = ExportRequest(items: [first, second], settings: .auditionDefault,
                                exportSettings: .default, outputDirectory: dir)
    let summary = try await AudioProcessor().process(request: request) { _ in }
    try #require(summary.failures.isEmpty, "\(summary.failures)")
    let analyzer = AudioAnalyzer()
    let a = try await analyzer.probeProperties(url: dir.appendingPathComponent("00_egy_erkezes.mp3"))
    let b = try await analyzer.probeProperties(url: dir.appendingPathComponent("01_ketto_melyseg.mp3"))
    #expect(a.title == "1. fejezet: Érkezés")
    #expect(b.title == "Eredeti cím")
}
