import AppKit
import Foundation
import UniformTypeIdentifiers

@MainActor
final class AppViewModel: ObservableObject {
    @Published var audioItems: [AudioItem] = []
    @Published var settings: LoudnessSettings = .auditionDefault
    @Published var exportSettings: ExportSettings = .default
    @Published var presets: [LoudnessPreset] = []
    @Published var selectedPresetID: UUID?
    @Published var projectName = "Untitled Project"
    @Published var processingState: ProcessingState = .idle
    @Published var isAnalyzing = false
    @Published var exportProgress: ExportProgress?
    @Published var analysisProgress: AnalysisProgress?
    @Published var lastErrorMessage: String?

    private let presetStore: PresetStore
    private let processor: AudioProcessor
    private let analyzer: AudioAnalyzer
    private let encoder = JSONEncoder()
    private let decoder = JSONDecoder()
    private var analysisTask: Task<Void, Never>?
    private var exportTask: Task<Void, Never>?
    private var analysisRunID = UUID()
    private var analysisQueueIDs: [UUID] = []
    private var analysisPendingIDs: Set<UUID> = []
    private var analysisCompletedIDs: Set<UUID> = []
    private var currentAnalyzingID: UUID?

    init(presetStore: PresetStore, processor: AudioProcessor, analyzer: AudioAnalyzer = AudioAnalyzer()) {
        self.presetStore = presetStore
        self.processor = processor
        self.analyzer = analyzer
        self.presets = presetStore.load()
        self.encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
    }

    func addAudioFiles(from urls: [URL]) {
        let allowedExtensions = Set(["wav", "mp3", "m4a", "aac", "aif", "aiff", "flac"])
        var knownPaths = Set(audioItems.map { $0.sourceURL.standardizedFileURL.path })
        let newItems = urls.flatMap { url -> [URL] in
            guard url.hasDirectoryPath else { return [url] }
            return (try? FileManager.default.contentsOfDirectory(
                at: url, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])) ?? []
        }
            .filter { !$0.lastPathComponent.hasPrefix("._") && !$0.hasDirectoryPath }
            .map(\.standardizedFileURL)
            .filter { allowedExtensions.contains($0.pathExtension.lowercased()) }
            .filter { knownPaths.insert($0.path).inserted }
            .map { AudioItem(sourceURL: $0) }

        audioItems.append(contentsOf: newItems)
        sortAudioItemsByName()
        assignDefaultOutputIndices()
        scanFileProperties(withIDs: newItems.map(\.id))
    }

    func chooseAudioFiles() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.audio, .folder]
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = true
        panel.canChooseFiles = true
        panel.message = "Choose the audio files you want to prepare for export."
        panel.prompt = "Add Files"

        guard panel.runModal() == .OK else { return }
        addAudioFiles(from: panel.urls)
    }

    func removeItems(at offsets: IndexSet) {
        let removedIDs = offsets.compactMap { audioItems.indices.contains($0) ? audioItems[$0].id : nil }
        audioItems.remove(atOffsets: offsets)
        handleRemovedItemIDs(removedIDs)
    }

    func removeItem(id: UUID) {
        audioItems.removeAll { $0.id == id }
        handleRemovedItemIDs([id])
    }

    func removeItems(withIDs ids: Set<UUID>) {
        guard !ids.isEmpty else { return }
        audioItems.removeAll { ids.contains($0.id) }
        handleRemovedItemIDs(Array(ids))
    }

    func applyPresetSelection() {
        guard let selectedPresetID, let preset = presets.first(where: { $0.id == selectedPresetID }) else {
            return
        }
        settings = preset.settings
        exportSettings = preset.exportSettings
    }

    func saveCurrentPreset(named name: String) {
        let preset = LoudnessPreset(name: name, settings: settings, exportSettings: exportSettings)
        presets.append(preset)
        selectedPresetID = preset.id
        persistPresets()
    }

    func overwriteSelectedPreset() {
        guard let selectedPresetID, let index = presets.firstIndex(where: { $0.id == selectedPresetID }) else {
            return
        }
        presets[index].settings = settings
        presets[index].exportSettings = exportSettings
        persistPresets()
    }

    func deleteSelectedPreset() {
        guard let selectedPresetID else { return }
        presets.removeAll { $0.id == selectedPresetID }
        self.selectedPresetID = nil
        persistPresets()
    }

    private func persistPresets() {
        do {
            try presetStore.save(presets)
        } catch {
            lastErrorMessage = "Could not save presets: \(error.localizedDescription)"
        }
    }

    func saveProject() {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.json]
        panel.nameFieldStringValue = "\(projectName).voicebookproject"
        panel.canCreateDirectories = true

        guard panel.runModal() == .OK, let url = panel.url else { return }

        let document = ProjectDocument(
            name: projectName,
            audioItems: audioItems,
            settings: settings,
            exportSettings: exportSettings,
            selectedPresetID: selectedPresetID,
            savedAt: Date()
        )

        do {
            let data = try encoder.encode(document)
            try data.write(to: url, options: .atomic)
        } catch {
            lastErrorMessage = error.localizedDescription
            processingState = .failed(error.localizedDescription)
        }
    }

    func openProject() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json]
        panel.canChooseDirectories = false
        panel.canChooseFiles = true

        guard panel.runModal() == .OK, let url = panel.url else { return }

        do {
            let data = try Data(contentsOf: url)
            let document = try decoder.decode(ProjectDocument.self, from: data)
            projectName = document.name
            audioItems = document.audioItems
            sortAudioItemsByName()
            assignDefaultOutputIndices()
            scanFileProperties(withIDs: audioItems.map(\.id))
            settings = document.settings
            exportSettings = document.exportSettings
            selectedPresetID = document.selectedPresetID
        } catch {
            lastErrorMessage = error.localizedDescription
            processingState = .failed(error.localizedDescription)
        }
    }

    func exportProcessedFiles() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true

        guard panel.runModal() == .OK, let outputURL = panel.url else { return }
        processingState = .running
        exportProgress = ExportProgress(
            completedCount: 0,
            totalCount: audioItems.count,
            activeFileNames: [],
            phase: "Preparing export"
        )

        let request = ExportRequest(
            items: audioItems,
            settings: settings,
            exportSettings: exportSettings,
            outputDirectory: outputURL
        )
        let processor = self.processor
        exportTask = Task {
            do {
                let summary = try await processor.process(request: request) { progress in
                    Task { @MainActor in
                        self.exportProgress = progress
                    }
                }
                exportProgress = ExportProgress(
                    completedCount: summary.exportedCount,
                    totalCount: request.items.count,
                    activeFileNames: [],
                    phase: "Completed"
                )
                if summary.failures.isEmpty {
                    processingState = .completed
                } else {
                    let details = summary.failures
                        .map { "\($0.fileName): \($0.message)" }
                        .joined(separator: "\n")
                    lastErrorMessage = "\(summary.failures.count) of \(request.items.count) file(s) failed to export:\n\(details)"
                    processingState = .failed("\(summary.failures.count) of \(request.items.count) file(s) failed")
                }
            } catch is CancellationError {
                exportProgress = nil
                processingState = .cancelled
            } catch {
                exportProgress = nil
                lastErrorMessage = error.localizedDescription
                processingState = .failed(error.localizedDescription)
            }
            exportTask = nil
        }
    }

    func cancelExport() {
        exportTask?.cancel()
    }

    func analyzeAllFiles() {
        analyzeItems(withIDs: audioItems.map(\.id))
    }

    func analyzeItem(id: UUID) {
        analyzeItems(withIDs: [id])
    }

    func scanAllFileProperties() {
        scanFileProperties(withIDs: audioItems.map(\.id))
    }

    private func scanFileProperties(withIDs ids: [UUID]) {
        guard !ids.isEmpty else { return }
        let analyzer = self.analyzer
        let idSet = Set(ids)
        let itemsToScan = audioItems.filter { idSet.contains($0.id) }

        Task {
            for item in itemsToScan {
                let result = try? await analyzer.analyzeFilePropertiesOnly(url: item.sourceURL)

                if let itemIndex = audioItems.firstIndex(where: { $0.id == item.id }),
                   let result {
                    let existing = audioItems[itemIndex].analysis
                    // Drop stale loudness values when the file changed since they were measured.
                    let loudnessIsCurrent = AudioAnalysis.isSameSourceVersion(existing?.sourceModifiedAt, result.sourceModifiedAt)
                    audioItems[itemIndex].analysis = AudioAnalysis(
                        durationSeconds: result.durationSeconds,
                        sampleRate: result.sampleRate,
                        channels: result.channels,
                        bitrate: result.bitrate,
                        codec: result.codec,
                        integratedLUFS: loudnessIsCurrent ? existing?.integratedLUFS : nil,
                        truePeakDBTP: loudnessIsCurrent ? existing?.truePeakDBTP : nil,
                        loudnessRangeLU: loudnessIsCurrent ? existing?.loudnessRangeLU : nil,
                        thresholdDB: loudnessIsCurrent ? existing?.thresholdDB : nil,
                        targetOffsetDB: loudnessIsCurrent ? existing?.targetOffsetDB : nil,
                        sourceModifiedAt: result.sourceModifiedAt,
                        sourceTitle: result.sourceTitle
                    )
                }
            }
        }
    }

    private func analyzeItems(withIDs ids: [UUID]) {
        guard !ids.isEmpty else { return }
        let idSet = Set(ids)
        let queueIDs = audioItems
            .filter { idSet.contains($0.id) }
            .map(\.id)
        startAnalysis(queueIDs: queueIDs, completedIDs: [])
    }

    private func startAnalysis(queueIDs: [UUID], completedIDs: Set<UUID>) {
        guard !queueIDs.isEmpty || !completedIDs.isEmpty else {
            analysisTask?.cancel()
            analysisTask = nil
            isAnalyzing = false
            analysisProgress = nil
            analysisQueueIDs = []
            analysisPendingIDs = []
            analysisCompletedIDs = []
            currentAnalyzingID = nil
            return
        }

        analysisTask?.cancel()
        analysisRunID = UUID()
        let runID = analysisRunID
        let analyzer = self.analyzer
        analysisQueueIDs = queueIDs
        analysisPendingIDs = Set(queueIDs)
        analysisCompletedIDs = completedIDs
        currentAnalyzingID = nil
        isAnalyzing = true
        analysisProgress = AnalysisProgress(
            currentIndex: completedIDs.count,
            totalCount: completedIDs.count + queueIDs.count,
            currentFileName: "",
            phase: "Preparing loudness analysis"
        )

        analysisTask = Task { [weak self] in
            guard let self else { return }

            for itemID in queueIDs {
                if Task.isCancelled { break }
                guard let item = audioItems.first(where: { $0.id == itemID }) else {
                    analysisPendingIDs.remove(itemID)
                    updateAnalysisProgress(phase: "Analyzing file", currentFileName: "")
                    continue
                }

                currentAnalyzingID = item.id
                updateAnalysisProgress(phase: "Measuring LUFS / TP", currentFileName: item.displayName)

                let result: (UUID, AudioAnalysis?, String?)
                do {
                    let analysis = try await analyzer.analyze(url: item.sourceURL)
                    result = (item.id, analysis, String?.none)
                } catch {
                    do {
                        let analysis = try await analyzer.analyzeFilePropertiesOnly(url: item.sourceURL)
                        result = (item.id, analysis, String?.some(error.localizedDescription))
                    } catch {
                        result = (item.id, AudioAnalysis?.none, String?.some(error.localizedDescription))
                    }
                }

                if Task.isCancelled { break }

                analysisPendingIDs.remove(result.0)
                analysisCompletedIDs.insert(result.0)
                currentAnalyzingID = nil

                if let itemIndex = audioItems.firstIndex(where: { $0.id == result.0 }) {
                    if let analysis = result.1 {
                        audioItems[itemIndex].analysis = analysis
                    }
                    audioItems[itemIndex].analysisIssue = result.2?.trimmingCharacters(in: .whitespacesAndNewlines).nilIfEmpty
                }

                updateAnalysisProgress(phase: "Measuring LUFS / TP", currentFileName: "")
            }

            if !Task.isCancelled, analysisRunID == runID {
                analysisProgress = AnalysisProgress(
                    currentIndex: analysisCompletedIDs.count,
                    totalCount: max(analysisCompletedIDs.count, analysisCompletedIDs.count + analysisQueueIDs.count),
                    currentFileName: "",
                    phase: "Completed"
                )
                isAnalyzing = false
                analysisTask = nil
                analysisQueueIDs = []
                analysisPendingIDs = []
                analysisCompletedIDs = []
                currentAnalyzingID = nil
            }
        }
    }

    private func handleRemovedItemIDs(_ ids: [UUID]) {
        guard !ids.isEmpty else { return }
        if audioItems.isEmpty {
            analysisTask?.cancel()
            analysisTask = nil
            isAnalyzing = false
            analysisProgress = nil
            analysisQueueIDs = []
            analysisPendingIDs = []
            analysisCompletedIDs = []
            currentAnalyzingID = nil
            return
        }

        if isAnalyzing {
            let removedCurrentItem = currentAnalyzingID.map { ids.contains($0) } ?? false
            analysisQueueIDs.removeAll { ids.contains($0) }
            analysisPendingIDs.subtract(ids)
            analysisCompletedIDs.subtract(ids)

            if removedCurrentItem {
                let remainingQueueIDs = analysisQueueIDs.filter { analysisPendingIDs.contains($0) }
                let completedIDs = analysisCompletedIDs
                analysisTask?.cancel()
                currentAnalyzingID = nil
                startAnalysis(queueIDs: remainingQueueIDs, completedIDs: completedIDs)
                return
            }

            updateAnalysisProgress(
                phase: analysisPendingIDs.isEmpty ? "Completed" : "Analyzing file",
                currentFileName: removedCurrentItem ? "" : (analysisProgress?.currentFileName ?? "")
            )

            if analysisPendingIDs.isEmpty, currentAnalyzingID == nil {
                isAnalyzing = false
                analysisTask = nil
            }
        }
    }

    private func sortAudioItemsByName() {
        audioItems.sort {
            $0.displayName.localizedStandardCompare($1.displayName) == .orderedAscending
        }
    }

    func setOutputIndex(_ value: String, for itemID: UUID) {
        guard let index = audioItems.firstIndex(where: { $0.id == itemID }) else { return }
        audioItems[index].outputIndex = value
        audioItems[index].hasCustomOutputIndex = true
    }

    private func updateAnalysisProgress(phase: String, currentFileName: String) {
        guard isAnalyzing else { return }
        let totalCount = max(analysisCompletedIDs.count + analysisPendingIDs.count + (currentAnalyzingID == nil ? 0 : 1), 1)
        let currentIndex = min(analysisCompletedIDs.count, totalCount)
        analysisProgress = AnalysisProgress(
            currentIndex: currentIndex,
            totalCount: totalCount,
            currentFileName: currentFileName,
            phase: phase
        )
    }

    private func assignDefaultOutputIndices() {
        for index in audioItems.indices where !audioItems[index].hasCustomOutputIndex || audioItems[index].outputIndex.isEmpty {
            audioItems[index].outputIndex = String(format: "%02d", index)
            audioItems[index].hasCustomOutputIndex = false
        }
    }
}
