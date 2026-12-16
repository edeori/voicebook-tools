import AppKit
let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
struct Update: Decodable {
 let percent: Double
 let phase, detail, result: String
}
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let window = NSWindow(contentRect: NSMakeRect(0,0,368,249), styleMask: [.titled,.closable,.miniaturizable], backing: .buffered, defer: false)
window.title = "Automata vágó · Tanítás"
window.isReleasedWhenClosed = false
window.level = .floating
window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
window.setFrameAutosaveName("VoicebookVersionMonitor")
if !window.setFrameUsingName("VoicebookVersionMonitor"), let screen = NSScreen.main {
    let r = screen.visibleFrame
    window.setFrameTopLeftPoint(NSPoint(x:r.maxX-388,y:r.maxY-20))
}
func label(_ y: CGFloat, _ size: CGFloat = 13, _ bold: Bool = false) -> NSTextField {
    let field = NSTextField(labelWithString: "")
    field.frame = NSMakeRect(17,y,334,22)
    field.font = NSFont.systemFont(ofSize: size, weight: bold ? .semibold : .regular)
    field.lineBreakMode = .byTruncatingMiddle
    window.contentView!.addSubview(field)
    return field
}
let status = label(210,16,true), summary = label(181)
let bar = NSProgressIndicator(frame:NSMakeRect(19,163,330,12))
bar.isIndeterminate = false
bar.maxValue = 1
window.contentView!.addSubview(bar)
let hideg = label(130), legy = label(108), model = label(79,13,true)
let current = label(51,12), footer = label(12,11)
footer.textColor = .secondaryLabelColor
current.textColor = .secondaryLabelColor
let folder = NSButton(title:"Mappa",target:nil,action:nil)
folder.frame = NSMakeRect(270,11,82,28)
window.contentView!.addSubview(folder)
class Actions: NSObject, NSWindowDelegate {
    func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }
    @objc func openFolder() { NSWorkspace.shared.open(root) }
}
let actions = Actions()
folder.target = actions
folder.action = #selector(Actions.openFolder)
window.delegate = actions
window.toolTipForMonitor()
extension NSWindow {
    func toolTipForMonitor() { contentView?.toolTip = "A bezárás csak ezt az ablakot zárja be. A tanítás folytatódik." }
}
func refresh() {
  guard let data = try? Data(contentsOf: root.appendingPathComponent("progress.json")),
        let state = try? JSONDecoder().decode(Update.self, from: data) else {return}
  status.stringValue = state.phase
  summary.stringValue = state.detail
  bar.doubleValue = state.percent/100
  hideg.stringValue = "Négy könyv · 68 felvétel"
  legy.stringValue = "A Model-3 és Model-4 változat megmarad."
  model.stringValue = state.result
  current.stringValue = "A bezárás nem állítja le a futást."
  footer.stringValue = String(format: "%.0f%%",state.percent) + "   ·   " +
     DateFormatter.localizedString(from: Date(),dateStyle:.none,timeStyle:.medium)
}
refresh()
Timer.scheduledTimer(withTimeInterval:2,repeats:true) { _ in refresh() }
window.makeKeyAndOrderFront(nil)
app.activate(ignoringOtherApps:true)
app.run()
