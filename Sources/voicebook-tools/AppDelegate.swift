import AppKit

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        try? LocalFileStager.prepareSession()
    }

    func applicationWillTerminate(_ notification: Notification) {
        LocalFileStager.cleanupSession()
    }
}
