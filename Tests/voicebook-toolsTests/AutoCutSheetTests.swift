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
