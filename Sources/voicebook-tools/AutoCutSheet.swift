import SwiftUI
import UniformTypeIdentifiers

struct AutoCutSheet: View {
  @State private var items: [AudioItem]

  let launchOutput: URL?
  @State private var bookFolder = URL(fileURLWithPath: NSHomeDirectory())
  @State private var bookTitle = ""
  @State private var activeOutput: URL?
  @State private var status = ""
  @State private var started = false
  @State private var showMacroHelp = false

  init(items: [AudioItem], title: String, launchOutput: URL? = nil) {
    self.launchOutput = launchOutput
    if let source = items.first?.sourceURL {
      let destination = AutoCutDestination(source: source, projectTitle: title)
      _bookFolder = State(initialValue: destination.book)
      _bookTitle = State(initialValue: destination.title)
      var folder = source.deletingLastPathComponent()
      for _ in 0..<3 {
        let pdfs = ((try? FileManager.default.contentsOfDirectory(
          at: folder, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])) ?? [])
          .filter { $0.pathExtension.lowercased() == "pdf" }
        if !pdfs.isEmpty {
          if pdfs.count == 1 { _manuscript = State(initialValue: pdfs[0].path) }
          break
        }
        if !["rx","media"].contains(folder.lastPathComponent.lowercased()) &&
            folder != source.deletingLastPathComponent().deletingLastPathComponent() { break }
        folder.deleteLastPathComponent()
      }
    }
    _items = State(initialValue: items)
  }
  @Environment(\.dismiss) private var dismiss
  private var engineRoot: URL {
    Bundle.main.resourceURL!.appendingPathComponent("AutoCut")
  }
  @State private var modelFile = "model.json"
  @State private var manuscript = ""
  @State private var starts: [UUID: String] = [:]
  @State private var errorText = ""
  @State private var job: Task<Void, Never>?

  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      HStack {
        Text("Studio One · Auto Cut").font(.title2.bold())
        Spacer()
        Button("Hangoskönyv macros") { showMacroHelp = true }
          .popover(isPresented: $showMacroHelp) {
            VStack(alignment: .leading, spacing: 10) {
              Text("Studio One · Hangoskönyv").font(.headline)
              Text("Open Macros (Arrangement) next to Q and choose Hangoskönyv on the left.")
              Text("If the page is missing, use the gear menu → Import… and choose Hangoskonyv.macropage in the exported project’s Voicebook folder.")
              Text("Drag a loop on the ruler. Rövidítés removes the loop interval across tracks. Hosszabbítás inserts that much time.")
              Text("Check that the interval contains only silence before shortening.").bold()
            }
            .padding().frame(width: 350)
          }
      }
      Text(
        "One track per file, in the order shown. Enter chapter starts in source seconds (e.g. 0 315.5). Leave blank to continue the previous chapter. Place internal boundaries in silence."
      )
      Text("Voiz · 0.5 s before each chapter, 3 s after a matched title, 4.5 s at the end")
      Text("Add a searchable PDF for spoken title detection, chapter names and markers every 50 pages. PDF jobs also re-transcribe the edit and mark unresolved gaps in Studio One.")
        .foregroundStyle(.secondary)
      ScrollView(.vertical) {
        VStack(spacing: 6) {
          ForEach(items) { item in
            HStack {
              if let index = items.firstIndex(where: { $0.id == item.id }) {
                Button {
                  items.swapAt(index, index - 1)
                } label: {
                  Image(systemName: "arrow.up")
                }
                .disabled(index == 0).buttonStyle(.borderless)
                Button {
                  items.swapAt(index, index + 1)
                } label: {
                  Image(systemName: "arrow.down")
                }
                .disabled(index == items.count - 1).buttonStyle(.borderless)
              }
              Text(item.displayName).lineLimit(1).truncationMode(.middle)
              Spacer()
              TextField(
                "Continuation",
                text: Binding(
                  get: { starts[item.id] ?? "0" },
                  set: { starts[item.id] = $0 }
                )
              ).frame(width: 170)
            }
            .disabled(job != nil)
            .padding(.horizontal, 8)
            Divider()
          }
        }
        .padding(.vertical, 6)
      }
      .scrollIndicators(.visible)
      .frame(height: 210)
      .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 8))
      Group {
        if launchOutput == nil {
          HStack {
            Button("Book folder…") {
              let panel = NSOpenPanel()
              panel.canChooseFiles = false
              panel.canChooseDirectories = true
              panel.canCreateDirectories = true
              panel.directoryURL = bookFolder
              if panel.runModal() == .OK, let chosen = panel.url {
                if bookTitle == bookFolder.lastPathComponent { bookTitle = chosen.lastPathComponent }
                bookFolder = chosen
              }
            }
            TextField("Book title", text: $bookTitle)
          }
          Text((activeOutput ?? AutoCutDestination.output(in: bookFolder, title: bookTitle))?.path
            ?? "Choose a valid, unused book title. Existing projects are preserved.")
            .font(.caption).lineLimit(1).truncationMode(.middle).textSelection(.enabled)
        }
        HStack {
          Picker("Model", selection: $modelFile) {
            Text("Default · " + defaultModel).tag("model.json")
            ForEach(["Model-3", "Model-4", "Model-5e"], id: \.self) { name in
              if name != defaultModel {
                Text(name + (name == "Model-3" ? " · original" : " · experimental")).tag(name + ".json")
              }
            }
          }
          .frame(width: 247)
          .help("Switch back to Model-3 to use the original cuts. Existing projects stay unchanged.")
          Text("Offline · Whisper").foregroundStyle(.secondary)
          Spacer()
          Button("Sort by filename") {
            items.sort { $0.displayName.localizedStandardCompare($1.displayName) == .orderedAscending }
          }
        }
        HStack {
          Button("Manuscript…") { manuscript = choose([.pdf, .plainText]) ?? manuscript }
          if manuscript.isEmpty {
            Text("Pauses only. Add a book for retake detection.")
          } else {
            Text(URL(fileURLWithPath: manuscript).lastPathComponent).lineLimit(1)
            Button("Remove") { manuscript = "" }
          }
        }
      }.disabled(job != nil)
      if !errorText.isEmpty {
        Text(errorText).foregroundStyle(.red).lineLimit(5).textSelection(.enabled)
      }
      HStack {
        Button("Close") { dismiss() }.disabled(job != nil).keyboardShortcut(.cancelAction)
        Spacer()
        if job != nil {
          ProgressView().controlSize(.small)
          Text(status.isEmpty ? "Preparing editable project…" : status).lineLimit(2)
          Button("Stop") { job?.cancel() }
        } else {
          Button("Create .song", action: run)
            .keyboardShortcut(.defaultAction)
        }
      }
    }
    .padding(22).frame(width: 620)
    .interactiveDismissDisabled(job != nil)
    .task {
      if launchOutput != nil && !started {
        started = true
        try? await Task.sleep(for: .seconds(1))
        if !Task.isCancelled && job == nil { run() }
      }
    }
  }

  private var defaultModel: String {
    (try? String(contentsOf: engineRoot.appendingPathComponent("default-model.txt"), encoding: .utf8))?
      .trimmingCharacters(in: .whitespacesAndNewlines) ?? "Default"
  }

  private func choose(_ types: [UTType]) -> String? {
    let panel = NSOpenPanel()
    panel.allowedContentTypes = types
    return panel.runModal() == .OK ? panel.url?.path : nil
  }

  private func run() {
    errorText = ""
    let engine = engineRoot.appendingPathComponent("bin/python3.12")
    guard FileManager.default.isExecutableFile(atPath: engine.path) else {
      errorText = "The offline editor is missing from this build."
      return
    }
    var args = ["-IB", engineRoot.appendingPathComponent("run.py").path,
                "auto-cut", "--desktop"] + items.map(\.sourcePath)
    args += ["--pause-model", engineRoot.appendingPathComponent(modelFile).path]
    if !manuscript.isEmpty { args += ["--book", manuscript] }
    for (index, item) in items.enumerated() {
      let times = (starts[item.id] ?? "0").split(whereSeparator: \.isWhitespace)
      if index == 0 && times.first != "0" {
        errorText = "The first file must start with 0."
        return
      }
      for time in times {
        args += ["--chapter", "\(index + 1):" + time.replacingOccurrences(of: ",", with: ".")]
      }
    }
    let url: URL
    let structured = launchOutput == nil || launchOutput?.hasDirectoryPath == true
    if structured {
      guard let output = AutoCutDestination.output(in: launchOutput ?? bookFolder, title: bookTitle) else {
        errorText = "Choose a valid, unused book title. Existing projects are preserved."
        return
      }
      url = output
      args.append("--book-layout")
    } else if let launchOutput {
      url = launchOutput
    } else { return }
    let folder = url.deletingLastPathComponent()
    let cache = structured ? folder.appendingPathComponent("Voicebook") : folder
    let progress = cache.appendingPathComponent(url.deletingPathExtension().lastPathComponent + ".work")
      .appendingPathComponent("progress.txt")
    status = ""
    args += ["--out", url.path]
    activeOutput = url
    job = Task {
      defer { job = nil; activeOutput = nil }
      do {
        let result = try await ToolProcessRunner.run(
          toolURL: engine, arguments: args, timeout: 172800) {
            if let text = try? String(contentsOf: progress, encoding: .utf8) {
              Task { @MainActor in status = text }
            }
          }
        if result.terminationStatus == 0 {
          NSWorkspace.shared.activateFileViewerSelecting([url])
          if result.stderr.contains("CHECK:") {
            errorText = "Project created. Check these sections before export:\n" +
              result.stderr.components(separatedBy: "CHECK:").dropFirst().joined()
          } else {
            dismiss()
          }
        } else {
          errorText = String(result.stderr.suffix(450))
        }
      } catch {
        errorText = error.localizedDescription
      }
    }
  }
}
