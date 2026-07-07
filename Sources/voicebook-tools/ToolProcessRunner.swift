import Darwin
import Foundation

struct ToolRunResult {
    let terminationStatus: Int32
    let stdout: String
    let stderr: String
}

enum ToolRunError: Error {
    case timedOut(timeout: TimeInterval, stdout: String, stderr: String)
}

enum ToolProcessRunner {
    /// Runs an external tool asynchronously with output capture.
    /// - Cancellation of the surrounding task terminates the tool and throws `CancellationError`.
    /// - On timeout the tool gets SIGTERM, then SIGKILL if it does not exit within a grace period.
    /// - `onPoll` fires periodically while the tool runs, so callers can read progress side files.
    static func run(
        toolURL: URL,
        arguments: [String],
        timeout: TimeInterval,
        onPoll: (@Sendable () -> Void)? = nil
    ) async throws -> ToolRunResult {
        let process = Process()
        process.executableURL = toolURL
        process.environment = ToolLocator.processEnvironment(for: toolURL)
        process.arguments = arguments

        let captureFiles = try ProcessCaptureFiles.create()
        defer { captureFiles.cleanup() }
        let stdoutHandle = try FileHandle(forWritingTo: captureFiles.stdoutURL)
        let stderrHandle = try FileHandle(forWritingTo: captureFiles.stderrURL)
        defer {
            try? stdoutHandle.close()
            try? stderrHandle.close()
        }
        process.standardOutput = stdoutHandle
        process.standardError = stderrHandle

        try process.run()

        let deadline = Date().addingTimeInterval(timeout)
        while process.isRunning {
            if Task.isCancelled {
                terminateAndReap(process)
                throw CancellationError()
            }
            if Date() >= deadline {
                terminateAndReap(process)
                throw ToolRunError.timedOut(
                    timeout: timeout,
                    stdout: captureFiles.readStdout(),
                    stderr: captureFiles.readStderr()
                )
            }
            onPoll?()
            try? await Task.sleep(nanoseconds: 200_000_000)
        }
        onPoll?()

        return ToolRunResult(
            terminationStatus: process.terminationStatus,
            stdout: captureFiles.readStdout(),
            stderr: captureFiles.readStderr()
        )
    }

    private static func terminateAndReap(_ process: Process) {
        guard process.isRunning else { return }
        process.terminate()
        let graceDeadline = Date().addingTimeInterval(3)
        while process.isRunning && Date() < graceDeadline {
            Thread.sleep(forTimeInterval: 0.05)
        }
        if process.isRunning {
            kill(process.processIdentifier, SIGKILL)
        }
    }
}

/// Parses ffmpeg `-progress <file>` output.
enum FFmpegProgress {
    static func makeProgressFileURL() -> URL {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("VoicebookTools-Progress", isDirectory: true)
        try? FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        return root.appendingPathComponent(UUID().uuidString + ".progress.txt")
    }

    static func latestOutTimeSeconds(fromFileAt url: URL) -> Double? {
        guard let contents = try? String(contentsOf: url, encoding: .utf8) else {
            return nil
        }
        return latestOutTimeSeconds(from: contents)
    }

    static func latestOutTimeSeconds(from progressOutput: String) -> Double? {
        var latestMicroseconds: Double?
        for line in progressOutput.split(separator: "\n").reversed() {
            guard line.hasPrefix("out_time_us=") || line.hasPrefix("out_time_ms=") else {
                continue
            }
            let value = line.dropFirst("out_time_us=".count)
            if let microseconds = Double(value) {
                latestMicroseconds = microseconds
                break
            }
        }
        guard let latestMicroseconds else { return nil }
        return latestMicroseconds / 1_000_000
    }
}

struct ProcessCaptureFiles {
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
