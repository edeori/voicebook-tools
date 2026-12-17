import AppKit
import SwiftUI
import Testing
@testable import voicebook_tools

@MainActor
@Test func autoCutListScrollsPastFirstPage() async throws {
    let tracks = (1...24).map { AudioItem(sourceURL: URL(fileURLWithPath: "/tmp/track-\($0).wav")) }
    let host = NSHostingView(rootView: AutoCutSheet(items: tracks, title: "Scroll test"))
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 620, height: 560),
                          styleMask: [.titled], backing: .buffered, defer: false)
    window.contentView = host
    host.layoutSubtreeIfNeeded()
    func scrollView(in view: NSView) -> NSScrollView? {
        if let scroll = view as? NSScrollView, scroll.bounds.height > 100 { return scroll }
        for child in view.subviews {
            if let scroll = scrollView(in: child) { return scroll }
        }
        return nil
    }
    let scroll = try #require(scrollView(in: host))
    let document = try #require(scroll.documentView)
    let end = document.bounds.height - scroll.contentView.bounds.height
    #expect(end > 210)
    scroll.contentView.scroll(to: NSPoint(x: 0, y: end))
    scroll.reflectScrolledClipView(scroll.contentView)
    #expect(scroll.documentVisibleRect.minY > 210)
}

@Test func autoCutBookFolderProtectsExistingProject() throws {
    let base = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: base) }
    let book = base.appendingPathComponent("Woman Down - Bukott nő", isDirectory: true)
    let rx = book.appendingPathComponent("RX/01.wav")
    let plan = AutoCutDestination(source: rx, projectTitle: "Untitled Project")
    #expect(plan.book.path == book.path)
    #expect(plan.title == "Woman Down - Bukott nő")
    let song = try #require(AutoCutDestination.output(in: plan.book, title: plan.title))
    #expect(song.path == book.path + "/Woman Down - Bukott nő/Woman Down - Bukott nő.song")
    try FileManager.default.createDirectory(at: song.deletingLastPathComponent(), withIntermediateDirectories: true)
    try Data().write(to: song)
    #expect(AutoCutDestination.output(in: book, title: plan.title + ".song") == nil)
    try FileManager.default.moveItem(at: song, to: song.deletingLastPathComponent().appendingPathComponent("Edited.song"))
    #expect(AutoCutDestination.output(in: book, title: plan.title) == nil)
    #expect(AutoCutDestination.output(in: book, title: "Another") != nil)
    #expect(AutoCutDestination.output(in: book, title: "../unsafe") == nil)
    #expect(AutoCutDestination.output(in: book, title: "  ") == nil)
    #expect(AutoCutDestination(source: rx, projectTitle: "Más cím").title == "Más cím")
}
