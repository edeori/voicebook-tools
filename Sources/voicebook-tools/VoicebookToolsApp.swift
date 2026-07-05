import SwiftUI

@main
struct VoicebookToolsApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var viewModel = AppViewModel(
        presetStore: PresetStore(),
        processor: AudioProcessor(),
        analyzer: AudioAnalyzer()
    )

    var body: some Scene {
        WindowGroup {
            ContentView(viewModel: viewModel)
                .frame(minWidth: 1120, minHeight: 700)
        }
        .windowResizability(.contentSize)
    }
}
