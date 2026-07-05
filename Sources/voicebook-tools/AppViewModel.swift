import AppKit
import Foundation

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
        let newItems = urls
            .filter { allowedExtensions.contains($0.pathExtension.lowercased()) }
            .map { AudioItem(sourceURL: $0) }

        audioItems.append(contentsOf: newItems)
        sortAudioItemsByName()
        assignDefaultOutputIndices()
        scanFileProperties(withIDs: newItems.map(\.id))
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
        try? presetStore.save(presets)
    }

    func overwriteSelectedPreset() {
        guard let selectedPresetID, let index = presets.firstIndex(where: { $0.id == selectedPresetID }) else {
            return
        }
        presets[index].settings = settings
        presets[index].exportSettings = exportSettings
        try? presetStore.save(presets)
    }

    func deleteSelectedPreset() {
        guard let selectedPresetID else { return }
        presets.removeAll { $0.id == selectedPresetID }
        self.selectedPresetID = nil
        try? presetStore.save(presets)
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
            currentIndex: 0,
            totalCount: audioItems.count,
            currentFileName: "",
            phase: "Preparing export"
        )

        let request = ExportRequest(
            items: audioItems,
            settings: settings,
            exportSettings: exportSettings,
            outputDirectory: outputURL
        )
        let processor = self.processor
        Task {
            do {
                try await Task.detached(priority: .userInitiated) {
                    try processor.process(request: request) { progress in
                        Task { @MainActor in
                            self.exportProgress = progress
                        }
                    }
                }.value
                exportProgress = ExportProgress(
                    currentIndex: audioItems.count,
                    totalCount: audioItems.count,
                    currentFileName: "",
                    phase: "Completed"
                )
                processingState = .completed
            } catch {
                exportProgress = nil
                lastErrorMessage = error.localizedDescription
                processingState = .failed(error.localizedDescription)
            }
        }
    }

    func analyzeAllFiles() {
        analyzeItems(withIDs: audioItems.map(\.id))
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
                let result = await Task.detached(priority: .userInitiated) {
                    try? analyzer.analyzeFilePropertiesOnly(url: item.sourceURL)
                }.value

                if let itemIndex = audioItems.firstIndex(where: { $0.id == item.id }),
                   let result {
                    let existing = audioItems[itemIndex].analysis
                    audioItems[itemIndex].analysis = AudioAnalysis(
                        durationSeconds: result.durationSeconds,
                        sampleRate: result.sampleRate,
                        channels: result.channels,
                        bitrate: result.bitrate,
                        codec: result.codec,
                        integratedLUFS: existing?.integratedLUFS,
                        truePeakDBTP: existing?.truePeakDBTP,
                        loudnessRangeLU: existing?.loudnessRangeLU,
                        thresholdDB: existing?.thresholdDB,
                        targetOffsetDB: existing?.targetOffsetDB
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

                let result: (UUID, AudioAnalysis?, String?) = await Task.detached(priority: .userInitiated) {
                    do {
                        let analysis = try analyzer.analyze(url: item.sourceURL)
                        return (item.id, analysis, String?.none)
                    } catch {
                        do {
                            let analysis = try analyzer.analyzeFilePropertiesOnly(url: item.sourceURL)
                            return (item.id, analysis, String?.some(error.localizedDescription))
                        } catch {
                            return (item.id, AudioAnalysis?.none, String?.some(error.localizedDescription))
                        }
                    }
                }.value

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
