import SwiftUI
import UniformTypeIdentifiers

struct ContentView: View {
    @ObservedObject var viewModel: AppViewModel
    @State private var presetName = ""
    @State private var selectedAudioItemIDs = Set<UUID>()
    @State private var isDropTargeted = false
    @State private var showAdvancedLoudness = false
    @State private var showAutoCut = false

    @State private var launchOutput: URL?
    @State private var didLaunch = false

    private let accent = Color(red: 0.36, green: 0.30, blue: 0.94)

    var body: some View {
        ZStack {
            LinearGradient(
                colors: [
                    Color(nsColor: .windowBackgroundColor),
                    Color(nsColor: .controlBackgroundColor).opacity(0.48)
                ],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
            .ignoresSafeArea()

            VStack(spacing: 0) {
                topBar

                if let message = viewModel.lastErrorMessage, !message.isEmpty {
                    errorBanner(message)
                        .padding(.horizontal, 20)
                        .padding(.bottom, 12)
                }

                if let progress = viewModel.exportProgress, viewModel.processingState.isRunning {
                    progressBanner(
                        title: "Exporting audio",
                        detail: progress.phase,
                        fileName: progress.currentFileName,
                        count: progress.countText,
                        fraction: progress.fractionCompleted,
                        tint: accent,
                        cancelAction: viewModel.cancelExport
                    )
                    .padding(.horizontal, 20)
                    .padding(.bottom, 12)
                } else if let progress = viewModel.analysisProgress, viewModel.isAnalyzing {
                    progressBanner(
                        title: "Measuring loudness",
                        detail: progress.phase,
                        fileName: progress.currentFileName,
                        count: "\(progress.currentIndex)/\(progress.totalCount)",
                        fraction: progress.fractionCompleted,
                        tint: .orange
                    )
                    .padding(.horizontal, 20)
                    .padding(.bottom, 12)
                }

                HStack(spacing: 0) {
                    fileWorkspace
                    Divider().opacity(0.6)
                    settingsInspector
                }

                footer
            }
        }
        .tint(accent)
        .task {
            guard !didLaunch else { return }
            didLaunch = true
            let args = CommandLine.arguments
            if let i = args.firstIndex(of: "--auto-cut-folder"), i+2 < args.count {
                viewModel.addAudioFiles(from: [URL(fileURLWithPath: args[i+1], isDirectory: true)])
                guard !viewModel.audioItems.isEmpty else { return }
                let destination = args[i+2]
                launchOutput = URL(fileURLWithPath: destination,
                                   isDirectory: !destination.lowercased().hasSuffix(".song"))
                NSApp.activate(ignoringOtherApps: true)
                showAutoCut = true
            }
        }
        .sheet(isPresented: $showAutoCut, onDismiss: { launchOutput = nil }) {
            AutoCutSheet(items: viewModel.audioItems, title: viewModel.projectName, launchOutput: launchOutput)
        }
    }

    private var topBar: some View {
        HStack(spacing: 14) {
            ZStack {
                RoundedRectangle(cornerRadius: 11, style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: [accent, Color(red: 0.16, green: 0.56, blue: 0.96)],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                Image(systemName: "waveform")
                    .font(.system(size: 19, weight: .semibold))
                    .foregroundStyle(.white)
            }
            .frame(width: 40, height: 40)
            .shadow(color: accent.opacity(0.25), radius: 8, y: 3)

            VStack(alignment: .leading, spacing: 2) {
                TextField("Project name", text: $viewModel.projectName)
                    .textFieldStyle(.plain)
                    .font(.system(size: 18, weight: .semibold))
                    .frame(maxWidth: 300)
                Text("Voicebook production workspace")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            Spacer(minLength: 20)

            HStack(spacing: 6) {
                Button(action: viewModel.openProject) {
                    Label("Open", systemImage: "folder")
                }
                .keyboardShortcut("o", modifiers: .command)

                Button(action: viewModel.saveProject) {
                    Label("Save", systemImage: "square.and.arrow.down")
                }
                .keyboardShortcut("s", modifiers: .command)
            }
            .buttonStyle(.borderless)

            Divider()
                .frame(height: 24)
                .padding(.horizontal, 4)

            Button("Auto Cut…") { showAutoCut = true }
                .disabled(viewModel.audioItems.isEmpty || viewModel.processingState.isRunning)

            Button(action: viewModel.exportProcessedFiles) {
                Label("Export \(viewModel.audioItems.count) \(viewModel.audioItems.count == 1 ? "file" : "files")", systemImage: "arrow.up.forward")
                    .fontWeight(.semibold)
                    .padding(.horizontal, 4)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)
            .keyboardShortcut(.return, modifiers: .command)
            .disabled(viewModel.audioItems.isEmpty || viewModel.processingState.isRunning)
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 14)
    }

    private var fileWorkspace: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .center, spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 8) {
                        Text("Audio files")
                            .font(.title2.weight(.semibold))
                        Text("\(viewModel.audioItems.count)")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(accent)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 3)
                            .background(accent.opacity(0.12), in: Capsule())
                    }
                    Text("Rename, inspect and prepare every chapter in one place.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }

                Spacer()

                if !selectedAudioItemIDs.isEmpty {
                    Button(role: .destructive) {
                        viewModel.removeItems(withIDs: selectedAudioItemIDs)
                        selectedAudioItemIDs.removeAll()
                    } label: {
                        Label("Remove \(selectedAudioItemIDs.count)", systemImage: "trash")
                    }
                }

                Menu {
                    Button("Refresh file information", systemImage: "arrow.clockwise") {
                        viewModel.scanAllFileProperties()
                    }
                    Button("Measure LUFS and true peak", systemImage: "waveform.badge.magnifyingglass") {
                        viewModel.analyzeAllFiles()
                    }
                } label: {
                    Image(systemName: "ellipsis")
                        .frame(width: 22)
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .disabled(viewModel.audioItems.isEmpty)

                Button(action: viewModel.chooseAudioFiles) {
                    Label("Add audio", systemImage: "plus")
                }
                .buttonStyle(.borderedProminent)
            }
            .padding(.horizontal, 24)
            .padding(.top, 22)
            .padding(.bottom, 16)

            if !viewModel.audioItems.isEmpty {
                summaryStrip
                    .padding(.horizontal, 24)
                    .padding(.bottom, 12)
            }

            ZStack {
                if viewModel.audioItems.isEmpty {
                    emptyDropZone
                        .padding(24)
                } else {
                    audioList
                }

                if isDropTargeted {
                    RoundedRectangle(cornerRadius: 18, style: .continuous)
                        .strokeBorder(accent, style: StrokeStyle(lineWidth: 3, dash: [9, 5]))
                        .background(accent.opacity(0.06), in: RoundedRectangle(cornerRadius: 18, style: .continuous))
                        .padding(12)
                        .allowsHitTesting(false)
                }
            }
            .dropDestination(for: URL.self) { urls, _ in
                viewModel.addAudioFiles(from: urls)
                return true
            } isTargeted: { targeted in
                isDropTargeted = targeted
            }
        }
        .frame(minWidth: 620, maxWidth: .infinity, maxHeight: .infinity)
    }

    private var summaryStrip: some View {
        HStack(spacing: 10) {
            summaryMetric(icon: "clock", value: totalDurationText, label: "Total duration")
            summaryMetric(icon: "waveform.path.ecg", value: "\(measuredItemCount)/\(viewModel.audioItems.count)", label: "Measured")
            summaryMetric(
                icon: "arrow.right.doc.on.clipboard",
                value: viewModel.exportSettings.format.rawValue,
                label: "Output"
            )
        }
    }

    private func summaryMetric(icon: String, value: String, label: String) -> some View {
        HStack(spacing: 10) {
            Image(systemName: icon)
                .font(.system(size: 14, weight: .medium))
                .foregroundStyle(accent)
                .frame(width: 28, height: 28)
                .background(accent.opacity(0.10), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            VStack(alignment: .leading, spacing: 1) {
                Text(value)
                    .font(.subheadline.weight(.semibold))
                    .lineLimit(1)
                Text(label)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 4)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .background(Color(nsColor: .controlBackgroundColor).opacity(0.72), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(Color.primary.opacity(0.06))
        }
        .frame(maxWidth: .infinity)
    }

    private var audioList: some View {
        List(selection: $selectedAudioItemIDs) {
            ForEach($viewModel.audioItems) { $item in
                audioRow(item: $item)
                    .tag(item.id)
                    .listRowInsets(EdgeInsets(top: 5, leading: 24, bottom: 5, trailing: 24))
                    .listRowSeparator(.hidden)
                    .listRowBackground(Color.clear)
            }
            .onDelete(perform: viewModel.removeItems)
        }
        .listStyle(.inset)
        .scrollContentBackground(.hidden)
        .onChange(of: viewModel.audioItems.map(\.id)) { _, currentIDs in
            selectedAudioItemIDs.formIntersection(currentIDs)
        }
    }

    private func audioRow(item: Binding<AudioItem>) -> some View {
        let value = item.wrappedValue
        let isSelected = selectedAudioItemIDs.contains(value.id)

        return VStack(alignment: .leading, spacing: 11) {
            HStack(alignment: .center, spacing: 12) {
                ZStack {
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(accent.opacity(isSelected ? 0.18 : 0.09))
                    Image(systemName: "waveform")
                        .font(.system(size: 16, weight: .medium))
                        .foregroundStyle(accent)
                }
                .frame(width: 38, height: 38)

                VStack(alignment: .leading, spacing: 3) {
                    Text(value.displayName)
                        .font(.headline)
                        .lineLimit(1)
                    HStack(spacing: 7) {
                        if let analysis = value.analysis {
                            Text(analysis.durationText)
                            Text("•")
                            Text(analysis.codec.uppercased())
                            Text("•")
                            Text(analysis.sampleRateText)
                            Text("•")
                            Text(analysis.channelText)
                        } else {
                            Text("Reading file information…")
                        }
                    }
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                }

                Spacer()

                if let analysis = value.analysis, analysis.integratedLUFS != nil {
                    measurementBadge(value: analysis.integratedLUFSText, label: "LOUDNESS")
                    measurementBadge(value: analysis.truePeakText, label: "TRUE PEAK")
                } else {
                    Button("Measure") {
                        viewModel.analyzeItem(id: value.id)
                    }
                    .buttonStyle(.borderless)
                    .disabled(viewModel.isAnalyzing)
                }

                Button {
                    viewModel.removeItem(id: value.id)
                } label: {
                    Image(systemName: "xmark")
                        .font(.caption.weight(.bold))
                        .foregroundStyle(.secondary)
                        .frame(width: 24, height: 24)
                        .background(Color.primary.opacity(0.055), in: Circle())
                }
                .buttonStyle(.plain)
                .help("Remove file")
            }

            HStack(spacing: 8) {
                TextField(
                    "00",
                    text: Binding(
                        get: { item.wrappedValue.outputIndex },
                        set: { viewModel.setOutputIndex($0, for: item.wrappedValue.id) }
                    )
                )
                .textFieldStyle(.plain)
                .font(.body.monospacedDigit().weight(.semibold))
                .multilineTextAlignment(.center)
                .frame(width: 48)
                .padding(.vertical, 8)
                .background(Color.primary.opacity(0.055), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                .help("Chapter index")

                TextField("File name", text: item.outputName)
                    .accessibilityLabel("Export file name")
                    .help("File name without the extension. Edit the embedded title below.")
                    .textFieldStyle(.plain)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 8)
                    .background(Color.primary.opacity(0.055), in: RoundedRectangle(cornerRadius: 8, style: .continuous))

                Text("→")
                    .foregroundStyle(.tertiary)

                Text(exportPreview(for: value))
                    .font(.caption.monospaced())
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .frame(maxWidth: 190, alignment: .leading)
            }

            HStack(spacing: 8) {
                Text("Title")
                    .font(.caption.weight(.medium))
                    .foregroundStyle(.secondary)
                    .frame(width: 48)
                TextField(value.defaultTitle, text: Binding(
                    get: { item.wrappedValue.titleOverride ?? "" },
                    set: { item.wrappedValue.titleOverride = $0.nilIfEmpty }
                ))
                .accessibilityLabel("Embedded title")
                .help("Saved in the audio file. Leave empty to use the original title or the readable file name.")
                .textFieldStyle(.roundedBorder)
                if value.titleOverride != nil {
                    Button("Reset") { item.wrappedValue.titleOverride = nil }
                        .buttonStyle(.borderless)
                }
            }

            if let issue = value.analysisIssue, !issue.isEmpty {
                Label(issue, systemImage: "exclamationmark.triangle.fill")
                    .font(.caption)
                    .foregroundStyle(.orange)
                    .lineLimit(2)
                    .textSelection(.enabled)
            }
        }
        .padding(14)
        .background(
            isSelected ? accent.opacity(0.11) : Color(nsColor: .controlBackgroundColor).opacity(0.78),
            in: RoundedRectangle(cornerRadius: 15, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: 15, style: .continuous)
                .stroke(isSelected ? accent.opacity(0.45) : Color.primary.opacity(0.065), lineWidth: isSelected ? 1.5 : 1)
        }
        .contentShape(RoundedRectangle(cornerRadius: 15, style: .continuous))
    }

    private func measurementBadge(value: String, label: String) -> some View {
        VStack(alignment: .trailing, spacing: 1) {
            Text(value)
                .font(.caption.monospacedDigit().weight(.semibold))
            Text(label)
                .font(.system(size: 8, weight: .bold))
                .foregroundStyle(.tertiary)
        }
    }

    private var emptyDropZone: some View {
        VStack(spacing: 16) {
            ZStack {
                Circle()
                    .fill(accent.opacity(0.10))
                Circle()
                    .stroke(accent.opacity(0.16), lineWidth: 1)
                    .padding(7)
                Image(systemName: "waveform.badge.plus")
                    .font(.system(size: 30, weight: .medium))
                    .foregroundStyle(accent)
            }
            .frame(width: 76, height: 76)

            VStack(spacing: 6) {
                Text("Bring your chapters together")
                    .font(.title3.weight(.semibold))
                Text("Drop audio files anywhere in this area, or choose them from your Mac.")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
            }

            Button(action: viewModel.chooseAudioFiles) {
                Label("Choose audio files", systemImage: "plus")
                    .padding(.horizontal, 6)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)

            Text("WAV · MP3 · M4A · AAC · AIFF · FLAC")
                .font(.caption2.weight(.medium))
                .foregroundStyle(.tertiary)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(nsColor: .controlBackgroundColor).opacity(0.42), in: RoundedRectangle(cornerRadius: 20, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .stroke(Color.primary.opacity(0.12), style: StrokeStyle(lineWidth: 1.5, dash: [8, 6]))
        }
    }

    private var settingsInspector: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Processing")
                        .font(.title2.weight(.semibold))
                    Text("Shape the final delivery.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }

                presetCard
                loudnessCard
                exportCard

                Button {
                    viewModel.settings = .auditionDefault
                } label: {
                    Label("Restore loudness defaults", systemImage: "arrow.counterclockwise")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
            }
            .padding(20)
        }
        .frame(width: 390)
        .frame(maxHeight: .infinity)
        .background(Color(nsColor: .windowBackgroundColor).opacity(0.45))
    }

    private var presetCard: some View {
        inspectorCard(title: "Preset", icon: "slider.horizontal.3") {
            Picker("Preset", selection: $viewModel.selectedPresetID) {
                Text("Custom settings").tag(UUID?.none)
                ForEach(viewModel.presets) { preset in
                    Text(preset.name).tag(UUID?.some(preset.id))
                }
            }
            .labelsHidden()
            .frame(maxWidth: .infinity)
            .onChange(of: viewModel.selectedPresetID) { _, _ in
                viewModel.applyPresetSelection()
            }

            HStack(spacing: 8) {
                TextField("New preset name", text: $presetName)
                    .textFieldStyle(.roundedBorder)

                Button {
                    savePreset()
                } label: {
                    Image(systemName: "plus")
                }
                .help("Save as a new preset")
                .disabled(presetName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)

                Button {
                    viewModel.overwriteSelectedPreset()
                } label: {
                    Image(systemName: "arrow.triangle.2.circlepath")
                }
                .help("Update selected preset")
                .disabled(viewModel.selectedPresetID == nil)

                Button(role: .destructive) {
                    viewModel.deleteSelectedPreset()
                } label: {
                    Image(systemName: "trash")
                }
                .help("Delete selected preset")
                .disabled(viewModel.selectedPresetID == nil)
            }
        }
    }

    private var loudnessCard: some View {
        inspectorCard(title: "Loudness", icon: "waveform.path.ecg") {
            HStack(spacing: 10) {
                numberField("Target", value: $viewModel.settings.targetLUFS, suffix: "LUFS", step: 0.1)
                numberField("True peak", value: $viewModel.settings.maxTruePeakDBTP, suffix: "dBTP", step: 0.1)
            }

            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text("True peak limiter")
                        .font(.subheadline.weight(.medium))
                    Text("Protects against output clipping")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Toggle("", isOn: $viewModel.settings.useTruePeakLimiting)
                    .labelsHidden()
                    .toggleStyle(.switch)
            }

            Divider().opacity(0.65)

            Button {
                withAnimation(.easeInOut(duration: 0.18)) {
                    showAdvancedLoudness.toggle()
                }
            } label: {
                HStack(spacing: 7) {
                    Image(systemName: "chevron.right")
                        .font(.caption.weight(.semibold))
                        .rotationEffect(.degrees(showAdvancedLoudness ? 90 : 0))
                    Text("Advanced")
                        .font(.subheadline.weight(.medium))
                    Spacer()
                }
                .frame(maxWidth: .infinity, minHeight: 28, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Advanced loudness settings")
            .accessibilityValue(showAdvancedLoudness ? "Expanded" : "Collapsed")

            if showAdvancedLoudness {
                VStack(spacing: 12) {
                    numberField("Tolerance", value: $viewModel.settings.toleranceLU, suffix: "LU", step: 0.1)

                    integerStepper(
                        "Look-ahead",
                        value: $viewModel.settings.lookAheadMilliseconds,
                        range: 1...1000,
                        suffix: "ms"
                    )
                    integerStepper(
                        "Release",
                        value: $viewModel.settings.releaseMilliseconds,
                        range: 1...5000,
                        suffix: "ms"
                    )

                    LabeledContent("Standard") {
                        Text("ITU-R BS.1770-3")
                            .foregroundStyle(.secondary)
                    }
                    .font(.caption)
                }
                .transition(.opacity.combined(with: .move(edge: .top)))
            }
        }
    }

    private var exportCard: some View {
        inspectorCard(title: "Export", icon: "arrow.up.doc") {
            VStack(alignment: .leading, spacing: 7) {
                Text("FORMAT")
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(.tertiary)
                Picker("Format", selection: $viewModel.exportSettings.format) {
                    ForEach(ExportFormat.allCases) { format in
                        Text(format.rawValue).tag(format)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
            }

            VStack(alignment: .leading, spacing: 7) {
                Text("CHANNELS")
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(.tertiary)
                Picker("Channels", selection: $viewModel.exportSettings.channelMode) {
                    ForEach(ChannelMode.allCases) { mode in
                        Text(mode.rawValue).tag(mode)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
            }

            if viewModel.exportSettings.format == .mp3 {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Text("MP3 quality")
                            .font(.subheadline.weight(.medium))
                        Spacer()
                        Text("\(viewModel.exportSettings.bitrateKbps) kbps")
                            .font(.subheadline.monospacedDigit().weight(.semibold))
                            .foregroundStyle(accent)
                    }
                    Slider(
                        value: Binding(
                            get: { Double(viewModel.exportSettings.bitrateKbps) },
                            set: { viewModel.exportSettings.bitrateKbps = Int($0.rounded() / 32) * 32 }
                        ),
                        in: 64...320,
                        step: 32
                    )
                    HStack {
                        Text("Smaller file")
                        Spacer()
                        Text("Higher quality")
                    }
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
                }
            }
        }
    }

    private func inspectorCard<Content: View>(
        title: String,
        icon: String,
        @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 8) {
                Image(systemName: icon)
                    .foregroundStyle(accent)
                Text(title)
                    .font(.headline)
            }

            content()
        }
        .padding(16)
        .background(Color(nsColor: .controlBackgroundColor).opacity(0.82), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .stroke(Color.primary.opacity(0.065))
        }
    }

    private func numberField(
        _ title: String,
        value: Binding<Double>,
        suffix: String,
        step: Double
    ) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title.uppercased())
                .font(.caption2.weight(.bold))
                .foregroundStyle(.tertiary)
            HStack(spacing: 6) {
                TextField(title, value: value, format: .number.precision(.fractionLength(1)))
                    .textFieldStyle(.plain)
                    .font(.body.monospacedDigit().weight(.semibold))
                Text(suffix)
                    .font(.caption.weight(.medium))
                    .foregroundStyle(.secondary)
                Stepper("", value: value, step: step)
                    .labelsHidden()
                    .controlSize(.small)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 8)
            .background(Color.primary.opacity(0.055), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
        }
        .frame(maxWidth: .infinity)
    }

    private func integerStepper(
        _ title: String,
        value: Binding<Int>,
        range: ClosedRange<Int>,
        suffix: String
    ) -> some View {
        HStack {
            Text(title)
                .font(.subheadline)
            Spacer()
            Text("\(value.wrappedValue) \(suffix)")
                .font(.subheadline.monospacedDigit())
                .foregroundStyle(.secondary)
            Stepper("", value: value, in: range)
                .labelsHidden()
                .controlSize(.small)
        }
    }

    private var footer: some View {
        HStack(spacing: 8) {
            Circle()
                .fill(statusColor)
                .frame(width: 7, height: 7)
            Text(footerStatusText)
                .font(.caption.weight(.medium))

            if let progress = viewModel.exportProgress, viewModel.processingState.isRunning, !progress.currentFileName.isEmpty {
                Text("·")
                    .foregroundStyle(.tertiary)
                Text(progress.currentFileName)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            } else if let progress = viewModel.analysisProgress, viewModel.isAnalyzing, !progress.currentFileName.isEmpty {
                Text("·")
                    .foregroundStyle(.tertiary)
                Text(progress.currentFileName)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }

            Spacer()
            Text("Voicebook Tools \(AppVersion.display)")
                .font(.caption)
                .foregroundStyle(.tertiary)
        }
        .padding(.horizontal, 20)
        .frame(height: 34)
        .background(.bar)
        .overlay(alignment: .top) { Divider().opacity(0.6) }
    }

    private func progressBanner(
        title: String,
        detail: String,
        fileName: String,
        count: String,
        fraction: Double,
        tint: Color,
        cancelAction: (() -> Void)? = nil
    ) -> some View {
        HStack(spacing: 14) {
            ZStack {
                Circle().fill(tint.opacity(0.12))
                Image(systemName: "waveform")
                    .foregroundStyle(tint)
            }
            .frame(width: 38, height: 38)

            VStack(alignment: .leading, spacing: 7) {
                HStack {
                    Text(title)
                        .font(.subheadline.weight(.semibold))
                    Text(detail)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Spacer()
                    Text(count)
                        .font(.caption.monospacedDigit().weight(.semibold))
                }
                ProgressView(value: fraction)
                    .tint(tint)
                if !fileName.isEmpty {
                    Text(fileName)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
            }

            if let cancelAction {
                Button("Cancel", role: .cancel, action: cancelAction)
            }
        }
        .padding(12)
        .background(tint.opacity(0.07), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(tint.opacity(0.16))
        }
    }

    private func errorBanner(_ message: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(.orange)
            VStack(alignment: .leading, spacing: 2) {
                Text("Something needs attention")
                    .font(.subheadline.weight(.semibold))
                Text(message)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
            }
            Spacer()
            Button {
                viewModel.lastErrorMessage = nil
            } label: {
                Image(systemName: "xmark")
            }
            .buttonStyle(.plain)
        }
        .padding(12)
        .background(Color.orange.opacity(0.08), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(Color.orange.opacity(0.18))
        }
    }

    private var measuredItemCount: Int {
        viewModel.audioItems.filter { $0.analysis?.integratedLUFS != nil }.count
    }

    private var totalDurationText: String {
        let totalSeconds = Int(viewModel.audioItems.compactMap { $0.analysis?.durationSeconds }.reduce(0, +).rounded())
        let hours = totalSeconds / 3600
        let minutes = (totalSeconds % 3600) / 60
        let seconds = totalSeconds % 60
        return hours > 0
            ? String(format: "%d:%02d:%02d", hours, minutes, seconds)
            : String(format: "%d:%02d", minutes, seconds)
    }

    private func exportPreview(for item: AudioItem) -> String {
        let outputExtension = viewModel.exportSettings.format.fileExtension ?? item.fileExtension.lowercased()
        return "\(item.exportedLabel).\(outputExtension)"
    }

    private func savePreset() {
        let trimmed = presetName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        viewModel.saveCurrentPreset(named: trimmed)
        presetName = ""
    }

    private var footerStatusText: String {
        switch viewModel.processingState {
        case .failed:
            return viewModel.lastErrorMessage == nil ? viewModel.processingState.statusText : "Export failed"
        default:
            if viewModel.isAnalyzing { return "Measuring audio" }
            return viewModel.processingState.statusText
        }
    }

    private var statusColor: Color {
        if viewModel.isAnalyzing || viewModel.processingState.isRunning { return .orange }
        switch viewModel.processingState {
        case .completed: return .green
        case .failed: return .red
        case .cancelled: return .secondary
        case .idle, .running: return accent
        }
    }
}
