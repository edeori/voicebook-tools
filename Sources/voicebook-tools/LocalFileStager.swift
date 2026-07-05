import Foundation
import Darwin

struct StagedLocalFile {
    let workingURL: URL
}

enum LocalFileStager {
    private static let sessionID = UUID().uuidString
    private static let sessionRoot = FileManager.default.temporaryDirectory
        .appendingPathComponent("VoicebookTools-Staging", isDirectory: true)
        .appendingPathComponent(sessionID, isDirectory: true)

    static func prepareSession() throws {
        try FileManager.default.createDirectory(at: sessionRoot, withIntermediateDirectories: true)
        try cleanupAbandonedSessions(except: sessionID)
    }

    static func stageIfNeeded(_ sourceURL: URL) throws -> StagedLocalFile {
        guard try shouldStageFile(at: sourceURL) else {
            return StagedLocalFile(workingURL: sourceURL)
        }

        try prepareSession()

        let sourceValues = try sourceURL.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey])
        let requiredBytes = Int64(sourceValues.fileSize ?? 0)
        try ensureEnoughFreeSpace(requiredBytes: requiredBytes)

        let stagedURL = sessionRoot
            .appendingPathComponent(UUID().uuidString)
            .appendingPathExtension(sourceURL.pathExtension)

        try FileManager.default.copyItem(at: sourceURL, to: stagedURL)

        return StagedLocalFile(workingURL: stagedURL)
    }

    static func cleanupSession() {
        try? FileManager.default.removeItem(at: sessionRoot)
    }

    static func shouldStagePath(_ path: String, fileSystemName: String?) -> Bool {
        guard path.hasPrefix("/Volumes/") else {
            return false
        }

        guard let normalized = fileSystemName?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
              !normalized.isEmpty else {
            return true
        }

        if normalized == "exfat" || normalized == "apfs" || normalized == "hfs" || normalized == "hfs+" {
            return false
        }

        if normalized.contains("msdos") || normalized.contains("fat") || normalized.contains("ntfs") {
            return true
        }

        return false
    }

    private static func cleanupAbandonedSessions(except currentSessionID: String) throws {
        let parent = sessionRoot.deletingLastPathComponent()
        guard FileManager.default.fileExists(atPath: parent.path) else { return }

        let entries = try FileManager.default.contentsOfDirectory(at: parent, includingPropertiesForKeys: nil)
        for entry in entries where entry.lastPathComponent != currentSessionID {
            try? FileManager.default.removeItem(at: entry)
        }
    }

    private static func ensureEnoughFreeSpace(requiredBytes: Int64) throws {
        let values = try sessionRoot.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
        let availableBytes = Int64(values.volumeAvailableCapacityForImportantUsage ?? 0)
        let safetyBuffer = Int64(100 * 1024 * 1024)

        guard availableBytes > requiredBytes + safetyBuffer else {
            let requiredMB = max(1, requiredBytes / (1024 * 1024))
            let availableMB = max(0, availableBytes / (1024 * 1024))
            throw NSError(
                domain: "VoicebookTools.LocalFileStager",
                code: 1,
                userInfo: [NSLocalizedDescriptionKey: "Not enough free space on the local drive to stage the external audio file. Required about \(requiredMB) MB, available about \(availableMB) MB."]
            )
        }
    }

    private static func shouldStageFile(at sourceURL: URL) throws -> Bool {
        let path = sourceURL.path
        guard path.hasPrefix("/Volumes/") else {
            return false
        }

        let fileSystemName = try fileSystemName(for: sourceURL)
        return shouldStagePath(path, fileSystemName: fileSystemName)
    }

    private static func fileSystemName(for url: URL) throws -> String? {
        var fileSystemInfo = statfs()
        let result = url.path.withCString { pointer in
            statfs(pointer, &fileSystemInfo)
        }

        guard result == 0 else {
            let message = String(cString: strerror(errno))
            throw NSError(
                domain: "VoicebookTools.LocalFileStager",
                code: Int(errno),
                userInfo: [NSLocalizedDescriptionKey: "Could not inspect the source volume for \(url.lastPathComponent): \(message)"]
            )
        }

        var fsTypeName = fileSystemInfo.f_fstypename
        let fsTypeNameSize = MemoryLayout.size(ofValue: fsTypeName)
        return withUnsafePointer(to: &fsTypeName) {
            $0.withMemoryRebound(to: CChar.self, capacity: fsTypeNameSize) {
                String(cString: $0)
            }
        }
    }
}
