import Foundation

struct ExportRequest: Sendable {
    let items: [AudioItem]
    let settings: LoudnessSettings
    let exportSettings: ExportSettings
    let outputDirectory: URL
}

struct AudioProcessor: Sendable {
    /// Processes every item, several in parallel. A failing file does not stop the batch;
    /// failures are collected into the returned summary. Cancelling the surrounding task
    /// terminates the running ffmpeg processes and throws `CancellationError`.
    func process(
        request: ExportRequest,
        progressHandler: @escaping @Sendable (ExportProgress) -> Void
    ) async throws -> ExportSummary {
        let analyzer = AudioAnalyzer()
        try FileManager.default.createDirectory(at: request.outputDirectory, withIntermediateDirectories: true)

        let jobs = Array(zip(request.items, resolvedOutputURLs(for: request)))
        let tracker = ExportProgressTracker(totalCount: jobs.count, progressHandler: progressHandler)
        let maxConcurrent = max(1, min(4, ProcessInfo.processInfo.activeProcessorCount / 2))

        var exportedCount = 0
        var failures: [ExportFileFailure] = []

        try await withThrowingTaskGroup(of: ExportFileFailure?.self) { group in
            var pendingJobs = jobs.makeIterator()

            func addJob(_ job: (AudioItem, URL)) {
                let (item, outputURL) = job
                group.addTask {
                    do {
                        try await self.exportItem(item, outputURL: outputURL, request: request, analyzer: analyzer, tracker: tracker)
                        await tracker.finishItem(id: item.id)
                        return nil
                    } catch is CancellationError {
                        throw CancellationError()
                    } catch {
                        await tracker.finishItem(id: item.id)
                        return ExportFileFailure(id: item.id, fileName: item.displayName, message: error.localizedDescription)
                    }
                }
            }

            for _ in 0..<maxConcurrent {
                guard let job = pendingJobs.next() else { break }
                addJob(job)
            }

            while let result = try await group.next() {
                if let failure = result {
                    failures.append(failure)
                } else {
                    exportedCount += 1
                }
                if let job = pendingJobs.next() {
                    addJob(job)
                }
            }
        }

        let itemOrder = Dictionary(uniqueKeysWithValues: request.items.enumerated().map { ($1.id, $0) })
        failures.sort { (itemOrder[$0.id] ?? 0) < (itemOrder[$1.id] ?? 0) }
        return ExportSummary(exportedCount: exportedCount, failures: failures)
    }

    private func exportItem(
        _ item: AudioItem,
        outputURL: URL,
        request: ExportRequest,
        analyzer: AudioAnalyzer,
        tracker: ExportProgressTracker
    ) async throws {
        await tracker.startItem(id: item.id, name: item.displayName, phase: "Preparing")
        do {
            let workingSourceURL = try LocalFileStager.stageIfNeeded(item.sourceURL).workingURL
            let sourceModifiedAt = AudioAnalyzer.sourceModificationDate(for: item.sourceURL)

            // Only trust a cached analysis if the file has not changed since it was measured.
            let cacheIsFresh = AudioAnalysis.isSameSourceVersion(item.analysis?.sourceModifiedAt, sourceModifiedAt)
            let cachedAnalysis = cacheIsFresh ? item.analysis : nil

            var exportItem = item
            exportItem.analysis = cachedAnalysis
            var sampleRate = cachedAnalysis?.sampleRate
            var durationSeconds = cachedAnalysis?.durationSeconds ?? 0
            if (sampleRate ?? 0) <= 0 || durationSeconds <= 0 {
                if let properties = try? await analyzer.probeProperties(url: workingSourceURL) {
                    if exportItem.titleOverride?.trimmingCharacters(in: .whitespacesAndNewlines).nilIfEmpty == nil {
                        exportItem.titleOverride = properties.title
                    }
                    sampleRate = properties.sampleRate
                    durationSeconds = properties.durationSeconds
                }
            }

            let measurement: LoudnormMeasurement
            let encodeBaseFraction: Double
            if let cachedMeasurement = cachedAnalysis?.loudnessMeasurement {
                measurement = cachedMeasurement
                encodeBaseFraction = 0
            } else {
                await tracker.updateItem(id: item.id, phase: "Measuring loudness", fraction: 0)
                let itemID = item.id
                measurement = try await analyzer.measureLoudness(
                    url: workingSourceURL,
                    targetLUFS: request.settings.targetLUFS,
                    targetTruePeak: request.settings.maxTruePeakDBTP,
                    durationSeconds: durationSeconds,
                    onProgress: { fraction in
                        Task {
                            await tracker.updateItem(id: itemID, phase: "Measuring loudness", fraction: fraction * 0.45)
                        }
                    }
                )
                encodeBaseFraction = 0.45
            }

            await tracker.updateItem(id: item.id, phase: "Normalizing and exporting", fraction: encodeBaseFraction)
            try await runExport(
                for: exportItem,
                inputURL: workingSourceURL,
                outputURL: outputURL,
                request: request,
                measurement: measurement,
                sourceSampleRate: sampleRate,
                durationSeconds: durationSeconds,
                encodeBaseFraction: encodeBaseFraction,
                tracker: tracker
            )
        } catch {
            try? FileManager.default.removeItem(at: outputURL)
            throw error
        }
    }

    private func runExport(
        for item: AudioItem,
        inputURL: URL,
        outputURL: URL,
        request: ExportRequest,
        measurement: LoudnormMeasurement,
        sourceSampleRate: Int?,
        durationSeconds: Double,
        encodeBaseFraction: Double,
        tracker: ExportProgressTracker
    ) async throws {
        let ffmpegURL = try resolveFFmpegForProcessing(measurement: measurement)
        let timeout = exportTimeout(forDuration: durationSeconds)

        let progressURL = FFmpegProgress.makeProgressFileURL()
        defer { try? FileManager.default.removeItem(at: progressURL) }

        let arguments = ["-nostdin", "-hide_banner", "-progress", progressURL.path] + ffmpegArguments(
            for: item,
            inputURL: inputURL,
            settings: request.settings,
            exportSettings: request.exportSettings,
            measurement: measurement,
            sourceSampleRate: sourceSampleRate,
            outputURL: outputURL
        )

        let itemID = item.id
        let encodeScale = 1 - encodeBaseFraction
        let result: ToolRunResult
        do {
            result = try await ToolProcessRunner.run(
                toolURL: ffmpegURL,
                arguments: arguments,
                timeout: timeout,
                onPoll: {
                    guard durationSeconds > 0,
                          let seconds = FFmpegProgress.latestOutTimeSeconds(fromFileAt: progressURL)
                    else { return }
                    let fraction = encodeBaseFraction + min(1, seconds / durationSeconds) * encodeScale
                    Task {
                        await tracker.updateItem(id: itemID, phase: "Normalizing and exporting", fraction: fraction)
                    }
                }
            )
        } catch let ToolRunError.timedOut(timeout, stdout, stderr) {
            throw NSError(
                domain: "VoicebookTools.AudioProcessor",
                code: 2,
                userInfo: [NSLocalizedDescriptionKey: diagnosticMessage(
                    stderr: stderr,
                    stdout: stdout,
                    inputURL: inputURL,
                    outputURL: outputURL,
                    ffmpegURL: ffmpegURL,
                    prefix: "Export timed out after \(Int(timeout.rounded()))s."
                )]
            )
        }

        guard result.terminationStatus == 0 else {
            throw NSError(
                domain: "VoicebookTools.AudioProcessor",
                code: Int(result.terminationStatus),
                userInfo: [NSLocalizedDescriptionKey: diagnosticMessage(
                    stderr: result.stderr,
                    stdout: result.stdout,
                    inputURL: inputURL,
                    outputURL: outputURL,
                    ffmpegURL: ffmpegURL
                )]
            )
        }
    }

    private func resolveFFmpegForProcessing(measurement: LoudnormMeasurement) throws -> URL {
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

    /// Assigns a unique output URL to every item; name collisions get a numeric suffix
    /// so files cannot silently overwrite each other.
    func resolvedOutputURLs(for request: ExportRequest) -> [URL] {
        var usedNames: Set<String> = []
        var urls: [URL] = []

        for item in request.items {
            let outputExtension = request.exportSettings.format.fileExtension ?? item.fileExtension
            let base = sanitizedFilename(for: item.exportedLabel)
            var candidate = base
            var counter = 2
            while usedNames.contains("\(candidate).\(outputExtension)".lowercased()) {
                candidate = "\(base)-\(counter)"
                counter += 1
            }
            usedNames.insert("\(candidate).\(outputExtension)".lowercased())
            urls.append(
                request.outputDirectory
                    .appendingPathComponent(candidate)
                    .appendingPathExtension(outputExtension)
            )
        }

        return urls
    }

    func ffmpegArguments(
        for item: AudioItem,
        inputURL: URL,
        settings: LoudnessSettings,
        exportSettings: ExportSettings,
        measurement: LoudnormMeasurement,
        sourceSampleRate: Int?,
        outputURL: URL
    ) -> [String] {
        let applyLoudnessCorrection = shouldApplyLoudnessCorrection(settings: settings, measurement: measurement)
        let filterChain = exportFilterChain(
            settings: settings,
            measurement: measurement,
            applyLoudnessCorrection: applyLoudnessCorrection
        )

        var arguments = [
            "-y",
            "-fflags", "+bitexact",
            "-i", inputURL.path,
            "-vn",
            "-af", filterChain,
        ]

        if applyLoudnessCorrection {
            // loudnorm internally resamples to 192 kHz; without an explicit rate the
            // exported file would keep that rate (or whatever the encoder clamps it to).
            arguments += ["-ar", "\(outputSampleRate(sourceSampleRate: sourceSampleRate, outputExtension: outputURL.pathExtension))"]
        }

        arguments += [
            "-ac", "\(exportSettings.channelMode.channelCount)",
            "-map_metadata", "-1",
            "-metadata", "title=\(item.embeddedTitle)",
            "-flags:a", "+bitexact",
            "-c:a", codec(for: outputURL.pathExtension),
        ]

        return arguments + bitrateArguments(for: exportSettings, outputExtension: outputURL.pathExtension) + [
            outputURL.path
        ]
    }

    func outputSampleRate(sourceSampleRate: Int?, outputExtension: String) -> Int {
        let source = (sourceSampleRate ?? 0) > 0 ? sourceSampleRate! : 44100
        guard outputExtension.lowercased() == "mp3" else {
            return source
        }

        let mp3Rates = [8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000]
        if mp3Rates.contains(source) {
            return source
        }
        return mp3Rates.min { abs($0 - source) < abs($1 - source) } ?? 44100
    }

    private func exportFilterChain(
        settings: LoudnessSettings,
        measurement: LoudnormMeasurement,
        applyLoudnessCorrection: Bool
    ) -> String {
        var filters: [String] = []

        if applyLoudnessCorrection {
            filters.append(loudnormSecondPassFilter(for: settings, measurement: measurement))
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
        measurement: LoudnormMeasurement
    ) -> String {
        let measuredLRA = max(1.0, measurement.loudnessRange ?? 7.0)
        let offset = measurement.offset ?? 0.0
        // When the alimiter handles true-peak limiting, relax loudnorm's own ceiling
        // so the gain stays linear and peaks are not limited twice.
        let loudnormTruePeak = settings.useTruePeakLimiting ? 0.0 : settings.maxTruePeakDBTP

        return [
            "loudnorm=I=\(settings.targetLUFS)",
            "LRA=\(measuredLRA)",
            "TP=\(loudnormTruePeak)",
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

    func exportTimeout(forDuration durationSeconds: TimeInterval) -> TimeInterval {
        if durationSeconds <= 0 {
            return 300
        }

        let scaledTimeout = max(300, durationSeconds * 1.5)
        return min(scaledTimeout, 7200)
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

private actor ExportProgressTracker {
    private let totalCount: Int
    private let progressHandler: @Sendable (ExportProgress) -> Void
    private var completedCount = 0
    private var active: [UUID: (name: String, phase: String, fraction: Double)] = [:]

    init(totalCount: Int, progressHandler: @escaping @Sendable (ExportProgress) -> Void) {
        self.totalCount = totalCount
        self.progressHandler = progressHandler
    }

    func startItem(id: UUID, name: String, phase: String) {
        active[id] = (name, phase, 0)
        emit()
    }

    func updateItem(id: UUID, phase: String, fraction: Double) {
        guard let entry = active[id] else { return }
        active[id] = (entry.name, phase, max(entry.fraction, min(1, fraction)))
        emit()
    }

    func finishItem(id: UUID) {
        active[id] = nil
        completedCount += 1
        emit()
    }

    private func emit() {
        let entries = active.values.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
        var phases: [String] = []
        for entry in entries where !phases.contains(entry.phase) {
            phases.append(entry.phase)
        }
        progressHandler(
            ExportProgress(
                completedCount: completedCount,
                totalCount: totalCount,
                activeFileNames: entries.map(\.name),
                phase: phases.isEmpty ? "Exporting" : phases.joined(separator: " / "),
                activeFraction: entries.reduce(0) { $0 + $1.fraction }
            )
        )
    }
}
