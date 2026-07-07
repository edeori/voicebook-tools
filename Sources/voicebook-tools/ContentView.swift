import SwiftUI
import UniformTypeIdentifiers

struct ContentView: View {
    @ObservedObject var viewModel: AppViewModel
    @State private var presetName = ""
    @State private var selectedAudioItemIDs = Set<UUID>()

    var body: some View {
        VStack(spacing: 0) {
            toolbar
            Divider()
            if let lastErrorMessage = viewModel.lastErrorMessage, !lastErrorMessage.isEmpty {
                errorBanner(lastErrorMessage)
                Divider()
            }
            if let exportProgress = viewModel.exportProgress, viewModel.processingState.isRunning {
                exportProgressBanner(exportProgress)
                Divider()
            }
            if let analysisProgress = viewModel.analysisProgress, viewModel.isAnalyzing {
                analysisProgressBanner(analysisProgress)
                Divider()
            }
            HStack(spacing: 0) {
                fileColumn
                Divider()
                settingsColumn
            }
            Divider()
            footer
        }
    }

    private var toolbar: some View {
        HStack {
            TextField("Project name", text: $viewModel.projectName)
                .textFieldStyle(.roundedBorder)
                .frame(maxWidth: 260)

            Button("Open Project") {
                viewModel.openProject()
            }

            Button("Save Project") {
                viewModel.saveProject()
            }

            Button("Measure LUFS / TP") {
                viewModel.analyzeAllFiles()
            }
            .disabled(viewModel.audioItems.isEmpty || viewModel.isAnalyzing)

            Spacer()

            Button("Export Processed Files") {
                viewModel.exportProcessedFiles()
            }
            .buttonStyle(.borderedProminent)
            .disabled(viewModel.audioItems.isEmpty || viewModel.processingState.isRunning)
        }
        .padding()
    }

    private var fileColumn: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Text("Audio Files")
                    .font(.title2.weight(.semibold))
                Spacer()
                Button("Refresh Info") {
                    viewModel.scanAllFileProperties()
                }
                .disabled(viewModel.audioItems.isEmpty)
                if !selectedAudioItemIDs.isEmpty {
                    Button("Delete \(selectedAudioItemIDs.count) Selected") {
                        viewModel.removeItems(withIDs: selectedAudioItemIDs)
                        selectedAudioItemIDs.removeAll()
                    }
                    .foregroundStyle(.red)
                }
            }

            Text("Drop files here, then set the exported name. The exported file gets the same name in the `title` metadata field.")
                .foregroundStyle(.secondary)

            List(selection: $selectedAudioItemIDs) {
                ForEach($viewModel.audioItems) { $item in
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(alignment: .firstTextBaseline, spacing: 12) {
                            Text(item.displayName)
                                .font(.headline)
                                .lineLimit(1)
                            Spacer()
                            Button {
                                viewModel.removeItem(id: item.id)
                            } label: {
                                Image(systemName: "trash")
                            }
                            .buttonStyle(.plain)
                            .foregroundStyle(.secondary)
                            .help("Remove file from project")
                            if let analysis = item.analysis {
                                Text(analysis.durationText)
                                    .font(.subheadline.monospacedDigit())
                                    .foregroundStyle(.secondary)
                            }
                        }
                        HStack(spacing: 8) {
                            TextField(
                                "00",
                                text: Binding(
                                    get: { item.outputIndex },
                                    set: { viewModel.setOutputIndex($0, for: item.id) }
                                )
                            )
                            .textFieldStyle(.roundedBorder)
                            .frame(width: 64)

                            TextField("New exported name", text: $item.outputName)
                                .textFieldStyle(.roundedBorder)
                        }
                        if let analysis = item.analysis {
                            Text(analysis.compactSummary)
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                            if analysis.bitrateText != "Unknown" {
                                Text("Bitrate \(analysis.bitrateText)")
                                    .font(.footnote)
                                    .foregroundStyle(.secondary)
                            }
                        } else {
                            Text("No metadata yet")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                        if let issue = item.analysisIssue, !issue.isEmpty {
                            Text(issue)
                                .font(.footnote)
                                .foregroundStyle(.orange)
                                .textSelection(.enabled)
                        }
                    }
                    .padding(.vertical, 6)
                }
                .onDelete(perform: viewModel.removeItems)
            }
            .onChange(of: viewModel.audioItems.map(\.id)) { _, currentIDs in
                let validIDs = Set(currentIDs)
                selectedAudioItemIDs = selectedAudioItemIDs.intersection(validIDs)
            }
            .dropDestination(for: URL.self) { items, _ in
                viewModel.addAudioFiles(from: items)
                return true
            }
            .overlay {
                if viewModel.audioItems.isEmpty {
                    RoundedRectangle(cornerRadius: 12)
                        .strokeBorder(style: StrokeStyle(lineWidth: 2, dash: [8]))
                        .foregroundStyle(.secondary)
                        .overlay {
                            Text("Drop WAV, MP3, M4A, AAC, AIFF or FLAC files")
                                .foregroundStyle(.secondary)
                        }
                        .padding(6)
                }
            }
        }
        .padding(24)
        .frame(minWidth: 520, maxWidth: .infinity, maxHeight: .infinity)
    }

    private var settingsColumn: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                Text("Loudness Match")
                    .font(.title2.weight(.semibold))

                Picker("Match To", selection: $viewModel.settings.standard) {
                    ForEach(LoudnessStandard.allCases) { standard in
                        Text(standard.rawValue).tag(standard)
                    }
                }

                HStack {
                    settingField("Target Loudness (LUFS)", value: $viewModel.settings.targetLUFS, step: 0.1)
                    settingField("Tolerance (LU)", value: $viewModel.settings.toleranceLU, step: 0.1)
                }

                HStack {
                    settingField("Max True Peak (dBTP)", value: $viewModel.settings.maxTruePeakDBTP, step: 0.1)
                    Stepper(value: $viewModel.settings.lookAheadMilliseconds, in: 1...1000) {
                        labeledValue("Look-Ahead Time", value: "\(viewModel.settings.lookAheadMilliseconds) ms")
                    }
                }

                HStack {
                    Stepper(value: $viewModel.settings.releaseMilliseconds, in: 1...5000) {
                        labeledValue("Release Time", value: "\(viewModel.settings.releaseMilliseconds) ms")
                    }
                    Toggle("Use True Peak Limiting", isOn: $viewModel.settings.useTruePeakLimiting)
                }

                Divider()

                VStack(alignment: .leading, spacing: 12) {
                    Text("Export")
                        .font(.headline)

                    Picker("Format", selection: $viewModel.exportSettings.format) {
                        ForEach(ExportFormat.allCases) { format in
                            Text(format.rawValue).tag(format)
                        }
                    }

                    Picker("Channels", selection: $viewModel.exportSettings.channelMode) {
                        ForEach(ChannelMode.allCases) { mode in
                            Text(mode.rawValue).tag(mode)
                        }
                    }

                    if viewModel.exportSettings.format == .mp3 {
                        Stepper(value: $viewModel.exportSettings.bitrateKbps, in: 64...320, step: 32) {
                            labeledValue("MP3 Bitrate", value: "\(viewModel.exportSettings.bitrateKbps) kbps")
                        }
                        Text("MP3 export supports low bitrates, including 64 kbps.")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                }

                Divider()

                VStack(alignment: .leading, spacing: 12) {
                    Text("Presets")
                        .font(.headline)

                    Picker("Saved Preset", selection: $viewModel.selectedPresetID) {
                        Text("None").tag(UUID?.none)
                        ForEach(viewModel.presets) { preset in
                            Text(preset.name).tag(UUID?.some(preset.id))
                        }
                    }
                    .onChange(of: viewModel.selectedPresetID) { _, _ in
                        viewModel.applyPresetSelection()
                    }

                    HStack {
                        TextField("Preset name", text: $presetName)
                        Button("Save New") {
                            let trimmed = presetName.trimmingCharacters(in: .whitespacesAndNewlines)
                            guard !trimmed.isEmpty else { return }
                            viewModel.saveCurrentPreset(named: trimmed)
                            presetName = ""
                        }
                        Button("Overwrite Selected") {
                            viewModel.overwriteSelectedPreset()
                        }
                        .disabled(viewModel.selectedPresetID == nil)
                        Button("Delete") {
                            viewModel.deleteSelectedPreset()
                        }
                        .disabled(viewModel.selectedPresetID == nil)
                    }
                }

                Button("Restore Adobe Default Values") {
                    viewModel.settings = .auditionDefault
                }
            }
            .padding(24)
        }
        .frame(minWidth: 500, idealWidth: 500, maxWidth: 500, maxHeight: .infinity)
    }

    private var footer: some View {
        HStack {
            Text(footerStatusText)
                .foregroundStyle(viewModel.processingState == .completed ? .green : .secondary)
            if let exportProgress = viewModel.exportProgress, viewModel.processingState.isRunning {
                Text(exportProgress.detailText)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            if viewModel.isAnalyzing {
                Text(viewModel.analysisProgress?.detailText ?? "Measuring LUFS / TP...")
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer()
            Text(AppVersion.display)
                .foregroundStyle(.secondary)
            Text("\(viewModel.audioItems.count) file(s)")
                .foregroundStyle(.secondary)
        }
        .padding()
    }

    private var footerStatusText: String {
        switch viewModel.processingState {
        case .failed:
            return viewModel.lastErrorMessage == nil ? viewModel.processingState.statusText : "Failed"
        default:
            return viewModel.processingState.statusText
        }
    }

    private func analysisProgressBanner(_ progress: AnalysisProgress) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Analysis in Progress")
                    .font(.headline)
                Spacer()
                Text("\(progress.currentIndex)/\(progress.totalCount)")
                    .foregroundStyle(.secondary)
            }

            ProgressView(value: progress.fractionCompleted)
                .progressViewStyle(.linear)

            Text(progress.phase)
                .font(.subheadline.weight(.medium))

            if !progress.currentFileName.isEmpty {
                Text(progress.currentFileName)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
        }
        .padding(.horizontal, 24)
        .padding(.vertical, 14)
        .background(Color.orange.opacity(0.08))
    }

    private func exportProgressBanner(_ progress: ExportProgress) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Export in Progress")
                    .font(.headline)
                Spacer()
                Text(progress.countText)
                    .foregroundStyle(.secondary)
                Button("Cancel") {
                    viewModel.cancelExport()
                }
            }

            ProgressView(value: progress.fractionCompleted)
                .progressViewStyle(.linear)

            Text(progress.phase)
                .font(.subheadline.weight(.medium))

            if !progress.currentFileName.isEmpty {
                Text(progress.currentFileName)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
        }
        .padding(.horizontal, 24)
        .padding(.vertical, 14)
        .background(Color.accentColor.opacity(0.08))
    }

    private func errorBanner(_ message: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text("Issue")
                .font(.headline)
            Text(message)
                .font(.subheadline)
                .textSelection(.enabled)
            Spacer()
            Button("Dismiss") {
                viewModel.lastErrorMessage = nil
            }
        }
        .padding(.horizontal, 24)
        .padding(.vertical, 14)
        .background(Color.orange.opacity(0.12))
    }

    private func settingField(_ title: String, value: Binding<Double>, step: Double) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(.subheadline.weight(.medium))
            HStack {
                TextField(title, value: value, format: .number.precision(.fractionLength(1)))
                    .textFieldStyle(.roundedBorder)
                Stepper("", value: value, step: step)
                    .labelsHidden()
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func labeledValue(_ title: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(.subheadline.weight(.medium))
            Text(value)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

}
