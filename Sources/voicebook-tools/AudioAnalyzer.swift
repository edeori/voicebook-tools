import Foundation

struct LoudnormMeasurement: Decodable, Equatable {
    var inputIntegrated: String?
    var inputLRA: String?
    var inputTP: String?
    var inputThreshold: String?
    var targetOffset: String?

    enum CodingKeys: String, CodingKey {
        case inputIntegrated = "input_i"
        case inputLRA = "input_lra"
        case inputTP = "input_tp"
        case inputThreshold = "input_thresh"
        case targetOffset = "target_offset"
    }

    var integratedLUFS: Double? {
        Double(inputIntegrated ?? "")
    }

    var loudnessRange: Double? {
        Double(inputLRA ?? "")
    }

    var truePeakDBTP: Double? {
        Double(inputTP ?? "")
    }

    var threshold: Double? {
        Double(inputThreshold ?? "")
    }

    var offset: Double? {
        Double(targetOffset ?? "")
    }
}

struct AudioFileProperties: Equatable, Sendable {
    var durationSeconds: Double
    var sampleRate: Int
    var channels: Int
    var bitrate: Int?
    var codec: String
    var title: String?
}

struct AudioAnalyzer: Sendable {
    func analyze(url: URL) async throws -> AudioAnalysis {
        let workingURL = try LocalFileStager.stageIfNeeded(url).workingURL
        let sourceModifiedAt = Self.sourceModificationDate(for: url)

        let properties = try await probeProperties(url: workingURL)
        let measurement = try await measureLoudnessWithFallback(
            url: workingURL,
            durationSeconds: properties.durationSeconds
        )

        return AudioAnalysis(
            durationSeconds: properties.durationSeconds,
            sampleRate: properties.sampleRate,
            channels: properties.channels,
            bitrate: properties.bitrate,
            codec: properties.codec,
            integratedLUFS: measurement.integratedLUFS,
            truePeakDBTP: measurement.truePeakDBTP,
            loudnessRangeLU: measurement.loudnessRange,
            thresholdDB: measurement.threshold,
            targetOffsetDB: measurement.offset,
            sourceModifiedAt: sourceModifiedAt,
            sourceTitle: properties.title
        )
    }

    func analyzeFilePropertiesOnly(url: URL) async throws -> AudioAnalysis {
        let workingURL = try LocalFileStager.stageIfNeeded(url).workingURL
        let sourceModifiedAt = Self.sourceModificationDate(for: url)
        let properties = try await probeProperties(url: workingURL)
        return AudioAnalysis(
            durationSeconds: properties.durationSeconds,
            sampleRate: properties.sampleRate,
            channels: properties.channels,
            bitrate: properties.bitrate,
            codec: properties.codec,
            integratedLUFS: nil,
            truePeakDBTP: nil,
            loudnessRangeLU: nil,
            thresholdDB: nil,
            targetOffsetDB: nil,
            sourceModifiedAt: sourceModifiedAt,
            sourceTitle: properties.title
        )
    }

    static func sourceModificationDate(for url: URL) -> Date? {
        (try? url.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
    }

    // MARK: - File properties via ffprobe

    func probeProperties(url: URL) async throws -> AudioFileProperties {
        let ffprobeURL = try ToolLocator.resolveTool(named: "ffprobe")
        let result = try await ToolProcessRunner.run(
            toolURL: ffprobeURL,
            arguments: [
                "-v", "error",
                "-print_format", "json",
                "-show_format",
                "-show_streams",
                url.path
            ],
            timeout: 60
        )

        guard result.terminationStatus == 0 else {
            throw NSError(
                domain: "VoicebookTools.AudioAnalyzer",
                code: Int(result.terminationStatus),
                userInfo: [NSLocalizedDescriptionKey: "ffprobe failed for \(url.lastPathComponent). \(String(result.stderr.trimmingCharacters(in: .whitespacesAndNewlines).prefix(500)))"]
            )
        }

        guard let data = result.stdout.data(using: .utf8) else {
            throw NSError(
                domain: "VoicebookTools.AudioAnalyzer",
                code: 5,
                userInfo: [NSLocalizedDescriptionKey: "Could not read ffprobe output for \(url.lastPathComponent)."]
            )
        }

        let output = try JSONDecoder().decode(FFProbeOutput.self, from: data)
        guard let stream = output.streams?.first(where: { $0.codecType == "audio" }) else {
            throw NSError(
                domain: "VoicebookTools.AudioAnalyzer",
                code: 1,
                userInfo: [NSLocalizedDescriptionKey: "No audio stream found in \(url.lastPathComponent)."]
            )
        }

        let duration = Double(stream.duration ?? "") ?? Double(output.format?.duration ?? "") ?? 0
        let bitrate = Int(stream.bitRate ?? "") ?? Int(output.format?.bitRate ?? "")

        return AudioFileProperties(
            durationSeconds: duration,
            sampleRate: Int(stream.sampleRate ?? "") ?? 0,
            channels: stream.channels ?? 0,
            bitrate: (bitrate ?? 0) > 0 ? bitrate : nil,
            codec: codecDisplayName(stream.codecName),
            title: output.format?.tags?.first { $0.key.lowercased() == "title" }?.value
        )
    }

    private func codecDisplayName(_ codecName: String?) -> String {
        guard let codecName, !codecName.isEmpty else { return "Unknown" }
        switch codecName.lowercased() {
        case "mp3", "mp3float":
            return "MP3"
        case "aac":
            return "AAC"
        case "flac":
            return "FLAC"
        case "alac":
            return "ALAC"
        case "opus":
            return "Opus"
        case "vorbis":
            return "Vorbis"
        default:
            if codecName.lowercased().hasPrefix("pcm_") {
                return "PCM"
            }
            return codecName.uppercased()
        }
    }

    // MARK: - Loudness measurement

    func loudnormMeasurementArguments(for url: URL, targetLUFS: Double, targetTruePeak: Double) -> [String] {
        [
            "-i", url.path,
            "-af", "loudnorm=I=\(targetLUFS):LRA=7:TP=\(targetTruePeak):print_format=json",
            "-f", "null",
            "-"
        ]
    }

    func measureLoudness(
        url: URL,
        targetLUFS: Double,
        targetTruePeak: Double,
        durationSeconds: Double? = nil,
        onProgress: (@Sendable (Double) -> Void)? = nil
    ) async throws -> LoudnormMeasurement {
        let workingURL = try LocalFileStager.stageIfNeeded(url).workingURL
        let knownDuration: Double
        if let durationSeconds, durationSeconds > 0 {
            knownDuration = durationSeconds
        } else {
            knownDuration = (try? await probeProperties(url: workingURL))?.durationSeconds ?? 0
        }
        return try await measureLoudnessWithFallback(
            url: workingURL,
            targetLUFS: targetLUFS,
            targetTruePeak: targetTruePeak,
            durationSeconds: knownDuration,
            onProgress: onProgress
        )
    }

    private func measureLoudnessWithFallback(
        url: URL,
        targetLUFS: Double = -21,
        targetTruePeak: Double = -2,
        durationSeconds: Double,
        onProgress: (@Sendable (Double) -> Void)? = nil
    ) async throws -> LoudnormMeasurement {
        let primaryURL = try ToolLocator.resolveTool(named: "ffmpeg")
        let arguments = loudnormMeasurementArguments(for: url, targetLUFS: targetLUFS, targetTruePeak: targetTruePeak)
        let fallbackURL = ToolLocator.resolveExternalToolIfAvailable(named: "ffmpeg")
        let timeout = measurementTimeout(forDuration: durationSeconds)

        if !ToolLocator.isResponsive(toolURL: primaryURL),
           let fallbackURL,
           fallbackURL.path != primaryURL.path {
            return try await measureLoudness(
                url: url,
                ffmpegURL: fallbackURL,
                arguments: arguments,
                timeout: timeout,
                durationSeconds: durationSeconds,
                onProgress: onProgress
            )
        }

        do {
            return try await measureLoudness(
                url: url,
                ffmpegURL: primaryURL,
                arguments: arguments,
                timeout: timeout,
                durationSeconds: durationSeconds,
                onProgress: onProgress
            )
        } catch is CancellationError {
            throw CancellationError()
        } catch {
            guard let fallbackURL,
                  fallbackURL.path != primaryURL.path
            else {
                throw error
            }

            return try await measureLoudness(
                url: url,
                ffmpegURL: fallbackURL,
                arguments: arguments,
                timeout: timeout,
                durationSeconds: durationSeconds,
                onProgress: onProgress
            )
        }
    }

    private func measureLoudness(
        url: URL,
        ffmpegURL: URL,
        arguments: [String],
        timeout: TimeInterval,
        durationSeconds: Double,
        onProgress: (@Sendable (Double) -> Void)?
    ) async throws -> LoudnormMeasurement {
        var fullArguments = ["-nostdin", "-hide_banner"]
        let progressURL = FFmpegProgress.makeProgressFileURL()
        defer { try? FileManager.default.removeItem(at: progressURL) }
        if onProgress != nil {
            fullArguments += ["-progress", progressURL.path]
        }
        fullArguments += arguments

        var onPoll: (@Sendable () -> Void)?
        if let onProgress {
            onPoll = {
                guard durationSeconds > 0,
                      let seconds = FFmpegProgress.latestOutTimeSeconds(fromFileAt: progressURL)
                else { return }
                onProgress(min(1, seconds / durationSeconds))
            }
        }

        let result: ToolRunResult
        do {
            result = try await ToolProcessRunner.run(
                toolURL: ffmpegURL,
                arguments: fullArguments,
                timeout: timeout,
                onPoll: onPoll
            )
        } catch let ToolRunError.timedOut(timeout, stdout, stderr) {
            throw NSError(
                domain: "VoicebookTools.AudioAnalyzer",
                code: 3,
                userInfo: [NSLocalizedDescriptionKey: diagnosticMessage(
                    stderr: stderr,
                    stdout: stdout,
                    fileURL: url,
                    ffmpegURL: ffmpegURL,
                    prefix: "Loudness analysis timed out after \(Int(timeout.rounded()))s."
                )]
            )
        }

        guard result.terminationStatus == 0 else {
            throw NSError(
                domain: "VoicebookTools.AudioAnalyzer",
                code: Int(result.terminationStatus),
                userInfo: [NSLocalizedDescriptionKey: diagnosticMessage(stderr: result.stderr, stdout: result.stdout, fileURL: url, ffmpegURL: ffmpegURL)]
            )
        }

        guard
            let jsonRange = result.stderr.range(of: "\\{[\\s\\S]*\\}", options: .regularExpression),
            let data = String(result.stderr[jsonRange]).data(using: .utf8)
        else {
            throw NSError(
                domain: "VoicebookTools.AudioAnalyzer",
                code: 2,
                userInfo: [NSLocalizedDescriptionKey: diagnosticMessage(stderr: result.stderr, stdout: result.stdout, fileURL: url, ffmpegURL: ffmpegURL, prefix: "Could not parse loudness analysis output.")]
            )
        }

        return try JSONDecoder().decode(LoudnormMeasurement.self, from: data)
    }

    func measurementTimeout(forDuration durationSeconds: TimeInterval) -> TimeInterval {
        if durationSeconds <= 0 {
            return 60
        }

        let scaledTimeout = 30 + (durationSeconds / 12)
        return min(max(60, scaledTimeout), 900)
    }

    private func diagnosticMessage(stderr: String, stdout: String, fileURL: URL, ffmpegURL: URL, prefix: String = "ffmpeg loudness analysis failed.") -> String {
        let trimmedStderr = stderr.trimmingCharacters(in: .whitespacesAndNewlines)
        let trimmedStdout = stdout.trimmingCharacters(in: .whitespacesAndNewlines)
        let detailSource = !trimmedStderr.isEmpty ? trimmedStderr : trimmedStdout
        let detail = detailSource.isEmpty ? "No ffmpeg output was returned." : String(detailSource.prefix(500))
        let removableHint = fileURL.path.contains("/Volumes/") ? " The file appears to be on an external volume." : ""
        return "\(prefix) Tool: \(ffmpegURL.lastPathComponent) at \(ffmpegURL.path). \(detail)\(removableHint)"
    }
}

private struct FFProbeOutput: Decodable {
    struct Stream: Decodable {
        var codecType: String?
        var codecName: String?
        var sampleRate: String?
        var channels: Int?
        var bitRate: String?
        var duration: String?

        enum CodingKeys: String, CodingKey {
            case codecType = "codec_type"
            case codecName = "codec_name"
            case sampleRate = "sample_rate"
            case channels
            case bitRate = "bit_rate"
            case duration
        }
    }

    struct Format: Decodable {
        var tags: [String: String]?
        var duration: String?
        var bitRate: String?

        enum CodingKeys: String, CodingKey {
            case duration, tags
            case bitRate = "bit_rate"
        }
    }

    var streams: [Stream]?
    var format: Format?
}
