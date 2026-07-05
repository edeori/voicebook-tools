import AVFoundation
import AudioToolbox
import CoreMedia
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

struct AudioAnalyzer: Sendable {
    func analyze(url: URL) throws -> AudioAnalysis {
        let workingURL = try LocalFileStager.stageIfNeeded(url).workingURL

        let assetAnalysis = try analyzeAsset(url: workingURL)
        let measurement = try measureLoudnessWithFallback(url: workingURL)

        return AudioAnalysis(
            durationSeconds: assetAnalysis.durationSeconds,
            sampleRate: assetAnalysis.sampleRate,
            channels: assetAnalysis.channels,
            bitrate: assetAnalysis.bitrate,
            codec: assetAnalysis.codec,
            integratedLUFS: measurement.integratedLUFS,
            truePeakDBTP: measurement.truePeakDBTP,
            loudnessRangeLU: measurement.loudnessRange,
            thresholdDB: measurement.threshold,
            targetOffsetDB: measurement.offset
        )
    }

    func analyzeFilePropertiesOnly(url: URL) throws -> AudioAnalysis {
        let workingURL = try LocalFileStager.stageIfNeeded(url).workingURL
        let assetAnalysis = try analyzeAsset(url: workingURL)
        return AudioAnalysis(
            durationSeconds: assetAnalysis.durationSeconds,
            sampleRate: assetAnalysis.sampleRate,
            channels: assetAnalysis.channels,
            bitrate: assetAnalysis.bitrate,
            codec: assetAnalysis.codec,
            integratedLUFS: nil,
            truePeakDBTP: nil,
            loudnessRangeLU: nil,
            thresholdDB: nil,
            targetOffsetDB: nil
        )
    }

    func loudnormArguments(for url: URL) -> [String] {
        loudnormMeasurementArguments(for: url, targetLUFS: -21, targetTruePeak: -2)
    }

    func loudnormMeasurementArguments(for url: URL, targetLUFS: Double, targetTruePeak: Double) -> [String] {
        [
            "-i", url.path,
            "-af", "loudnorm=I=\(targetLUFS):LRA=7:TP=\(targetTruePeak):print_format=json",
            "-f", "null",
            "-"
        ]
    }

    func measureLoudness(url: URL, targetLUFS: Double, targetTruePeak: Double) throws -> LoudnormMeasurement {
        let workingURL = try LocalFileStager.stageIfNeeded(url).workingURL
        return try measureLoudnessWithFallback(url: workingURL, targetLUFS: targetLUFS, targetTruePeak: targetTruePeak)
    }

    private func measureLoudness(url: URL, ffmpegURL: URL) throws -> LoudnormMeasurement {
        try measureLoudness(
            url: url,
            ffmpegURL: ffmpegURL,
            arguments: loudnormMeasurementArguments(for: url, targetLUFS: -21, targetTruePeak: -2),
            timeout: measurementTimeout(for: url)
        )
    }

    private func measureLoudnessWithFallback(url: URL, targetLUFS: Double = -21, targetTruePeak: Double = -2) throws -> LoudnormMeasurement {
        let primaryURL = try ToolLocator.resolveTool(named: "ffmpeg")
        let arguments = loudnormMeasurementArguments(for: url, targetLUFS: targetLUFS, targetTruePeak: targetTruePeak)
        let fallbackURL = ToolLocator.resolveExternalToolIfAvailable(named: "ffmpeg")
        let timeout = measurementTimeout(for: url)

        if !ToolLocator.isResponsive(toolURL: primaryURL),
           let fallbackURL,
           fallbackURL.path != primaryURL.path {
            return try measureLoudness(url: url, ffmpegURL: fallbackURL, arguments: arguments, timeout: timeout)
        }

        do {
            return try measureLoudness(url: url, ffmpegURL: primaryURL, arguments: arguments, timeout: timeout)
        } catch {
            guard let fallbackURL,
                  fallbackURL.path != primaryURL.path
            else {
                throw error
            }

            return try measureLoudness(url: url, ffmpegURL: fallbackURL, arguments: arguments, timeout: timeout)
        }
    }

    private func measureLoudness(url: URL, ffmpegURL: URL, arguments: [String], timeout: TimeInterval) throws -> LoudnormMeasurement {
        let process = Process()
        process.executableURL = ffmpegURL
        process.environment = ToolLocator.processEnvironment()
        process.arguments = ["-nostdin", "-hide_banner"] + arguments

        let captureFiles = try ProcessCaptureFiles.create()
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

        let stderr = captureFiles.readStderr()
        let stdout = captureFiles.readStdout()
        guard process.terminationStatus == 0 else {
            throw NSError(
                domain: "VoicebookTools.AudioAnalyzer",
                code: Int(process.terminationStatus),
                userInfo: [NSLocalizedDescriptionKey: diagnosticMessage(stderr: stderr, stdout: stdout, fileURL: url, ffmpegURL: ffmpegURL)]
            )
        }

        guard
            let jsonRange = stderr.range(of: "\\{[\\s\\S]*\\}", options: .regularExpression),
            let data = String(stderr[jsonRange]).data(using: .utf8)
        else {
            throw NSError(
                domain: "VoicebookTools.AudioAnalyzer",
                code: 2,
                userInfo: [NSLocalizedDescriptionKey: diagnosticMessage(stderr: stderr, stdout: stdout, fileURL: url, ffmpegURL: ffmpegURL, prefix: "Could not parse loudness analysis output.")]
            )
        }

        return try JSONDecoder().decode(LoudnormMeasurement.self, from: data)
    }

    private func analyzeAsset(url: URL) throws -> (durationSeconds: Double, sampleRate: Int, channels: Int, bitrate: Int?, codec: String) {
        let asset = AVURLAsset(url: url)
        let tracks = asset.tracks(withMediaType: .audio)

        guard let track = tracks.first else {
            throw NSError(
                domain: "VoicebookTools.AudioAnalyzer",
                code: 1,
                userInfo: [NSLocalizedDescriptionKey: "No audio stream found in \(url.lastPathComponent)."]
            )
        }

        let durationSeconds = asset.duration.seconds.isFinite ? asset.duration.seconds : 0
        let bitrate = Int(track.estimatedDataRate.rounded())
        let formatDescription = track.formatDescriptions.first.map { $0 as! CMAudioFormatDescription }

        let asbd = formatDescription.flatMap { CMAudioFormatDescriptionGetStreamBasicDescription($0)?.pointee }
        let sampleRate = Int(asbd?.mSampleRate ?? 0)
        let channels = Int(asbd?.mChannelsPerFrame ?? 0)
        let codec = formatDescription.map(codecName(for:)) ?? "Unknown"

        return (durationSeconds, sampleRate, channels, bitrate > 0 ? bitrate : nil, codec)
    }

    private func codecName(for formatDescription: CMAudioFormatDescription) -> String {
        let subtype = CMFormatDescriptionGetMediaSubType(formatDescription)

        switch subtype {
        case kAudioFormatMPEG4AAC:
            return "AAC"
        case kAudioFormatMPEGLayer3:
            return "MP3"
        case kAudioFormatLinearPCM:
            return "PCM"
        case kAudioFormatFLAC:
            return "FLAC"
        case kAudioFormatAppleLossless:
            return "ALAC"
        case kAudioFormatOpus:
            return "Opus"
        default:
            return fourCCString(subtype)
        }
    }

    private func fourCCString(_ value: FourCharCode) -> String {
        let bytes: [UInt8] = [
            UInt8((value >> 24) & 0xff),
            UInt8((value >> 16) & 0xff),
            UInt8((value >> 8) & 0xff),
            UInt8(value & 0xff)
        ]

        if bytes.allSatisfy({ $0 >= 32 && $0 <= 126 }) {
            return String(bytes: bytes, encoding: .ascii) ?? "Unknown"
        }

        return "0x" + String(value, radix: 16, uppercase: true)
    }

    private func waitForProcess(_ process: Process, timeout: TimeInterval) -> Bool {
        let semaphore = DispatchSemaphore(value: 0)
        process.terminationHandler = { _ in
            semaphore.signal()
        }
        return semaphore.wait(timeout: .now() + timeout) == .success
    }

    func measurementTimeout(for url: URL) -> TimeInterval {
        let durationSeconds = (try? audioDurationSeconds(for: url)) ?? 0
        return measurementTimeout(forDuration: durationSeconds)
    }

    func measurementTimeout(forDuration durationSeconds: TimeInterval) -> TimeInterval {
        if durationSeconds <= 0 {
            return 60
        }

        let scaledTimeout = 30 + (durationSeconds / 12)
        return min(max(60, scaledTimeout), 900)
    }

    private func audioDurationSeconds(for url: URL) throws -> TimeInterval {
        let asset = AVURLAsset(url: url)
        let duration = asset.duration.seconds
        guard duration.isFinite, duration > 0 else {
            throw NSError(
                domain: "VoicebookTools.AudioAnalyzer",
                code: 4,
                userInfo: [NSLocalizedDescriptionKey: "Could not determine the duration of \(url.lastPathComponent)."]
            )
        }
        return duration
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

private struct ProcessCaptureFiles {
    let stdoutURL: URL
    let stderrURL: URL

    static func create() throws -> ProcessCaptureFiles {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("VoicebookTools-ProcessCapture", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)

        let stdoutURL = root.appendingPathComponent(UUID().uuidString + ".stdout.txt")
        let stderrURL = root.appendingPathComponent(UUID().uuidString + ".stderr.txt")
        FileManager.default.createFile(atPath: stdoutURL.path, contents: Data())
        FileManager.default.createFile(atPath: stderrURL.path, contents: Data())
        return ProcessCaptureFiles(stdoutURL: stdoutURL, stderrURL: stderrURL)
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
