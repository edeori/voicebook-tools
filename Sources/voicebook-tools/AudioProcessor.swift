import AVFoundation
import Foundation

struct ExportRequest {
    let items: [AudioItem]
    let settings: LoudnessSettings
    let exportSettings: ExportSettings
    let outputDirectory: URL
}

struct AudioProcessor: Sendable {
    func process(request: ExportRequest, progressHandler: @escaping @Sendable (ExportProgress) -> Void) throws {
        let analyzer = AudioAnalyzer()
        try FileManager.default.createDirectory(at: request.outputDirectory, withIntermediateDirectories: true)

        for (index, item) in request.items.enumerated() {
            try processSingleItem(
                item,
                index: index,
                totalCount: request.items.count,
                request: request,
                analyzer: analyzer,
                progressHandler: progressHandler
            )
        }
    }

    private func processSingleItem(
        _ item: AudioItem,
        index: Int,
        totalCount: Int,
        request: ExportRequest,
        analyzer: AudioAnalyzer,
        progressHandler: @escaping @Sendable (ExportProgress) -> Void
    ) throws {
        let workingSourceURL = try LocalFileStager.stageIfNeeded(item.sourceURL).workingURL

        progressHandler(
            ExportProgress(
                currentIndex: index + 1,
                totalCount: totalCount,
                currentFileName: item.displayName,
                phase: "Measuring loudness"
            )
        )
        let measurement = try item.analysis?.loudnessMeasurement ?? analyzer.measureLoudness(
            url: workingSourceURL,
            targetLUFS: request.settings.targetLUFS,
            targetTruePeak: request.settings.maxTruePeakDBTP
        )

        progressHandler(
            ExportProgress(
                currentIndex: index + 1,
                totalCount: totalCount,
                currentFileName: item.displayName,
                phase: "Normalizing and exporting"
            )
        )
        let outputExtension = request.exportSettings.format.fileExtension ?? item.fileExtension
        let outputURL = request.outputDirectory
            .appendingPathComponent(sanitizedFilename(for: item.exportedLabel))
            .appendingPathExtension(outputExtension)

        let ffmpegURL = try resolveFFmpegForProcessing(inputURL: workingSourceURL, measurement: measurement)
        let process = Process()
        process.executableURL = ffmpegURL
        process.environment = ToolLocator.processEnvironment()
        process.arguments = ["-nostdin", "-hide_banner"] + ffmpegArguments(
            for: item,
            inputURL: workingSourceURL,
            settings: request.settings,
            exportSettings: request.exportSettings,
            measurement: measurement,
            outputURL: outputURL
        )
        let timeout = exportTimeout(for: workingSourceURL)

        let captureFiles = try ExportProcessCaptureFiles.create()
        defer { captureFiles.cleanup() }
        process.standardError = try FileHandle(forWritingTo: captureFiles.stderrURL)
        process.standardOutput = try FileHandle(forWritingTo: captureFiles.stdoutURL)

        try process.run()
        let completed = waitForProcess(process, timeout: timeout)
        if !completed {
            process.terminate()
            let stderr = captureFiles.readStderr()
            let stdout = captureFiles.readStdout()
            throw NSError(
                domain: "VoicebookTools.AudioProcessor",
                code: 2,
                userInfo: [NSLocalizedDescriptionKey: diagnosticMessage(
                    stderr: stderr,
                    stdout: stdout,
                    inputURL: workingSourceURL,
                    outputURL: outputURL,
                    ffmpegURL: ffmpegURL,
                    prefix: "Export timed out after \(Int(timeout.rounded()))s."
                )]
            )
        }

        let stderr = captureFiles.readStderr()
        let stdout = captureFiles.readStdout()
        guard process.terminationStatus == 0 else {
            throw NSError(
                domain: "VoicebookTools.AudioProcessor",
                code: Int(process.terminationStatus),
                userInfo: [NSLocalizedDescriptionKey: diagnosticMessage(
                    stderr: stderr,
                    stdout: stdout,
                    inputURL: workingSourceURL,
                    outputURL: outputURL,
                    ffmpegURL: ffmpegURL
                )]
            )
        }
    }

    private func resolveFFmpegForProcessing(inputURL: URL, measurement: LoudnormMeasurement) throws -> URL {
        let primaryURL = try ToolLocator.resolveTool(named: "ffmpeg")
        guard let fallbackURL = ToolLocator.resolveExternalToolIfAvailable(named: "ffmpeg"),
              fallbackURL.path != primaryURL.path else {
            return primaryURL
        }

        if !ToolLocator.isResponsive(toolURL: primaryURL) {
            return fallbackURL
        }

        if measurement.integratedLUFS == nil {
            return fallbackURL
        }

        return primaryURL
    }

    func ffmpegArguments(
        for item: AudioItem,
        inputURL: URL,
        settings: LoudnessSettings,
        exportSettings: ExportSettings,
        measurement: LoudnormMeasurement,
        outputURL: URL
    ) -> [String] {
        let filterChain = exportFilterChain(
            settings: settings,
            exportSettings: exportSettings,
            measurement: measurement
        )

        return [
            "-y",
            "-fflags", "+bitexact",
            "-i", inputURL.path,
            "-vn",
            "-af", filterChain,
            "-ac", "\(exportSettings.channelMode.channelCount)",
            "-map_metadata", "-1",
            "-metadata", "title=\(item.exportedLabel)",
            "-flags:a", "+bitexact",
            "-c:a", codec(for: outputURL.pathExtension),
        ] + bitrateArguments(for: exportSettings, outputExtension: outputURL.pathExtension) + [
            outputURL.path
        ]
    }

    private func exportFilterChain(
        settings: LoudnessSettings,
        exportSettings: ExportSettings,
        measurement: LoudnormMeasurement
    ) -> String {
        var filters: [String] = []

        if shouldApplyLoudnessCorrection(settings: settings, measurement: measurement) {
            filters.append(loudnormSecondPassFilter(for: settings, exportSettings: exportSettings, measurement: measurement))
        }

        if settings.useTruePeakLimiting {
            filters.append(limiterFilter(for: settings))
        }

        return filters.isEmpty ? "anull" : filters.joined(separator: ",")
    }

    private func shouldApplyLoudnessCorrection(settings: LoudnessSettings, measurement: LoudnormMeasurement) -> Bool {
        guard let integratedLUFS = measurement.integratedLUFS else {
            return true
        }
        return abs(integratedLUFS - settings.targetLUFS) > settings.toleranceLU
    }

    private func loudnormSecondPassFilter(
        for settings: LoudnessSettings,
        exportSettings: ExportSettings,
        measurement: LoudnormMeasurement
    ) -> String {
        let measuredLRA = max(1.0, measurement.loudnessRange ?? 7.0)
        let offset = measurement.offset ?? 0.0

        return [
            "loudnorm=I=\(settings.targetLUFS)",
            "LRA=\(measuredLRA)",
            "TP=\(settings.maxTruePeakDBTP)",
            "measured_I=\(measurement.integratedLUFS ?? settings.targetLUFS)",
            "measured_LRA=\(measuredLRA)",
            "measured_TP=\(measurement.truePeakDBTP ?? settings.maxTruePeakDBTP)",
            "measured_thresh=\(measurement.threshold ?? -70.0)",
            "offset=\(offset)",
            "linear=true",
            "dual_mono=false"
        ].joined(separator: ":")
    }

    private func limiterFilter(for settings: LoudnessSettings) -> String {
        let linearLimit = pow(10.0, settings.maxTruePeakDBTP / 20.0)
        return [
            "alimiter=limit=\(linearLimit)",
            "attack=\(max(0.1, Double(settings.lookAheadMilliseconds)))",
            "release=\(max(1.0, Double(settings.releaseMilliseconds)))",
            "level=false",
            "latency=true"
        ].joined(separator: ":")
    }

    private func sanitizedFilename(for value: String) -> String {
        let invalidCharacters = CharacterSet(charactersIn: "/\\:?%*|\"<>")
        let cleaned = value.components(separatedBy: invalidCharacters).joined(separator: "-")
        return cleaned.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "untitled" : cleaned
    }

    private func codec(for fileExtension: String) -> String {
        switch fileExtension.lowercased() {
        case "mp3":
            return "libmp3lame"
        case "wav":
            return "pcm_s16le"
        case "aif", "aiff":
            return "pcm_s16be"
        case "flac":
            return "flac"
        case "m4a", "aac", "mp4":
            return "aac"
        default:
            return "aac"
        }
    }

    private func bitrateArguments(for exportSettings: ExportSettings, outputExtension: String) -> [String] {
        guard outputExtension.lowercased() == "mp3" else {
            return []
        }
        return ["-b:a", "\(exportSettings.bitrateKbps)k"]
    }

    func exportTimeout(for inputURL: URL) -> TimeInterval {
        let durationSeconds = (try? audioDurationSeconds(for: inputURL)) ?? 0
        return exportTimeout(forDuration: durationSeconds)
    }

    func exportTimeout(forDuration durationSeconds: TimeInterval) -> TimeInterval {
        if durationSeconds <= 0 {
            return 300
        }

        let scaledTimeout = max(300, durationSeconds * 1.5)
        return min(scaledTimeout, 7200)
    }

    private func audioDurationSeconds(for url: URL) throws -> TimeInterval {
        let asset = AVURLAsset(url: url)
        let duration = asset.duration.seconds
        guard duration.isFinite, duration > 0 else {
            throw NSError(
                domain: "VoicebookTools.AudioProcessor",
                code: 3,
                userInfo: [NSLocalizedDescriptionKey: "Could not determine the duration of \(url.lastPathComponent)."]
            )
        }
        return duration
    }

    private func waitForProcess(_ process: Process, timeout: TimeInterval) -> Bool {
        let semaphore = DispatchSemaphore(value: 0)
        process.terminationHandler = { _ in
            semaphore.signal()
        }
        return semaphore.wait(timeout: .now() + timeout) == .success
    }

    private func diagnosticMessage(
        stderr: String,
        stdout: String,
        inputURL: URL,
        outputURL: URL,
        ffmpegURL: URL,
        prefix: String = "ffmpeg export failed."
    ) -> String {
        let trimmedStderr = stderr.trimmingCharacters(in: .whitespacesAndNewlines)
        let trimmedStdout = stdout.trimmingCharacters(in: .whitespacesAndNewlines)
        let detailSource = !trimmedStderr.isEmpty ? trimmedStderr : trimmedStdout
        let detail = detailSource.isEmpty ? "No ffmpeg output was returned." : String(detailSource.prefix(1500))
        let removableHint = inputURL.path.contains("/Volumes/") ? " The source file appears to be on an external volume." : ""
        return "\(prefix) Tool: \(ffmpegURL.lastPathComponent) at \(ffmpegURL.path). Output: \(outputURL.lastPathComponent). \(detail)\(removableHint)"
    }
}

private struct ExportProcessCaptureFiles {
    let stdoutURL: URL
    let stderrURL: URL

    static func create() throws -> ExportProcessCaptureFiles {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("VoicebookTools-ExportCapture", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)

        let stdoutURL = root.appendingPathComponent(UUID().uuidString + ".stdout.txt")
        let stderrURL = root.appendingPathComponent(UUID().uuidString + ".stderr.txt")
        FileManager.default.createFile(atPath: stdoutURL.path, contents: Data())
        FileManager.default.createFile(atPath: stderrURL.path, contents: Data())
        return ExportProcessCaptureFiles(stdoutURL: stdoutURL, stderrURL: stderrURL)
    }

    func readStdout() -> String {
        (try? String(contentsOf: stdoutURL, encoding: .utf8)) ?? ""
    }

    func readStderr() -> String {
        (try? String(contentsOf: stderrURL, encoding: .utf8)) ?? ""
    }

    func cleanup() {
        try? FileManager.default.removeItem(at: stdoutURL)
        try? FileManager.default.removeItem(at: stderrURL)
    }
}
