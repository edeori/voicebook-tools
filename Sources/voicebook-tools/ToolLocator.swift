import Foundation

enum ToolLocator {
    static func resolveTool(named tool: String) throws -> URL {
        if let bundledTool = bundledToolURL(named: tool) {
            return bundledTool
        }

        let homebrewPath = "/opt/homebrew/bin/\(tool)"
        if FileManager.default.isExecutableFile(atPath: homebrewPath) {
            return URL(fileURLWithPath: homebrewPath)
        }

        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/which")
        process.arguments = [tool]

        let output = Pipe()
        process.standardOutput = output
        try process.run()
        process.waitUntilExit()

        let data = output.fileHandleForReading.readDataToEndOfFile()
        let path = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard !path.isEmpty else {
            throw NSError(
                domain: "VoicebookTools.ToolLocator",
                code: 1,
                userInfo: [NSLocalizedDescriptionKey: "\(tool) was not found in the app bundle or on this Mac."]
            )
        }

        return URL(fileURLWithPath: path)
    }

    static func resolveExternalToolIfAvailable(named tool: String) -> URL? {
        let homebrewPath = "/opt/homebrew/bin/\(tool)"
        if FileManager.default.isExecutableFile(atPath: homebrewPath) {
            return URL(fileURLWithPath: homebrewPath)
        }

        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/which")
        process.arguments = [tool]

        let output = Pipe()
        process.standardOutput = output
        do {
            try process.run()
            process.waitUntilExit()
        } catch {
            return nil
        }

        let data = output.fileHandleForReading.readDataToEndOfFile()
        let path = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard !path.isEmpty else {
            return nil
        }

        let url = URL(fileURLWithPath: path)
        return bundledToolURL(named: tool)?.path == url.path ? nil : url
    }

    static func processEnvironment(for toolURL: URL) -> [String: String] {
        var environment = ProcessInfo.processInfo.environment
        // The bundled dylibs are only guaranteed to match the bundled ffmpeg/ffprobe
        // build; injecting them into an external (e.g. Homebrew) tool can break it.
        if isBundledTool(toolURL), let frameworksPath = Bundle.main.privateFrameworksURL?.path {
            environment["DYLD_LIBRARY_PATH"] = frameworksPath
        }
        return environment
    }

    private static func isBundledTool(_ toolURL: URL) -> Bool {
        guard let resourceURL = Bundle.main.resourceURL else {
            return false
        }
        return toolURL.path.hasPrefix(resourceURL.path + "/")
    }

    static func isResponsive(toolURL: URL, timeout: TimeInterval = 3) -> Bool {
        let process = Process()
        process.executableURL = toolURL
        process.environment = processEnvironment(for: toolURL)
        process.arguments = ["-version"]
        process.standardOutput = Pipe()
        process.standardError = Pipe()

        do {
            try process.run()
        } catch {
            return false
        }

        let deadline = Date().addingTimeInterval(timeout)
        while process.isRunning && Date() < deadline {
            Thread.sleep(forTimeInterval: 0.05)
        }

        if process.isRunning {
            process.terminate()
            return false
        }

        return process.terminationStatus == 0
    }

    private static func bundledToolURL(named tool: String) -> URL? {
        guard let resourceURL = Bundle.main.resourceURL else {
            return nil
        }

        let bundledURL = resourceURL.appendingPathComponent("bin/\(tool)")
        return FileManager.default.isExecutableFile(atPath: bundledURL.path) ? bundledURL : nil
    }
}
