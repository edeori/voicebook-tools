import AppKit

let root = URL(fileURLWithPath: "/Volumes/Moth Worm/Notion/Vago-TANITAS-2026-12-12/kor-3", isDirectory: true)
struct Item: Decodable {
    let source, book, split: String
    let seconds: Double
    var stem: String { URL(fileURLWithPath: source).deletingPathExtension().lastPathComponent }
}
struct State: Decodable { let files: Int; let complete: Bool }
struct Workers: Decodable { let pids: [Int32] }
func read<T: Decodable>(_ path: String) throws -> T {
    try JSONDecoder().decode(T.self, from: Data(contentsOf: root.appendingPathComponent(path)))
}
func exists(_ path: String) -> Bool {
    FileManager.default.fileExists(atPath: root.appendingPathComponent(path).path)
}
func duration(_ seconds: Double) -> String {
    let m = Int(seconds/60)
    return String(format: "%d:%02d", m/60, m%60)
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let window = NSWindow(contentRect: NSMakeRect(0,0,368,249), styleMask: [.titled,.closable,.miniaturizable], backing: .buffered, defer: false)
window.title = "Automata vágó · Tanítás"
window.isReleasedWhenClosed = false
window.level = .floating
window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
window.setFrameAutosaveName("VoicebookTrainingMonitor")
if !window.setFrameUsingName("VoicebookTrainingMonitor"), let screen = NSScreen.main {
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
    footer.stringValue = "Frissítve " + DateFormatter.localizedString(from: Date(),dateStyle:.none,timeStyle:.medium) + "  ·  15 mp-enként"
    do {
        let items: [Item] = try read("manifest.json")
        let state: State = try read("allapot.json")
        let workers: Workers = try read("workers.json")
        let finished = exists("vegso/szoveg/RIPORT.md")
        let done = items.filter { exists("atirat/"+$0.stem+".json") }
        var audio = done.reduce(0.0){$0+$1.seconds}
        let total = items.reduce(0.0){$0+$1.seconds}
        var active = ""
        for item in items where !done.contains(where: {$0.source == item.source}) {
            let path = root.appendingPathComponent("blokkok/"+item.stem)
            let files = (try? FileManager.default.contentsOfDirectory(atPath:path.path)) ?? []
            var part = 0.0
            for file in files where file.hasSuffix(".json") {
                if let t = Double(file.dropLast(5)), t >= 0 && t < item.seconds {
                    part += min(300,item.seconds-t)
                }
            }
            audio += part
            if !files.isEmpty { active = item.stem + "  ·  " + duration(part) + " / " + duration(item.seconds) }
        }
        let needed = [!exists("asr-ready.json"), !state.complete, !finished]
        let stopped = needed.indices.contains { needed[$0] && (!workers.pids.indices.contains($0) || kill(workers.pids[$0],0) != 0) }
        status.stringValue = finished ? "●  A végső mérés elkészült" : stopped ? "●  Egy folyamat nem fut" : state.complete ? "●  Végső ellenőrzés" : "●  Tanítás folyamatban"
        status.textColor = stopped ? .systemOrange : .systemGreen
        bar.doubleValue = audio/max(total,1)
        summary.stringValue = String(format:"Átírt hang   %.1f%%     %@ / %@  (óra:perc)",bar.doubleValue*100,duration(audio),duration(total))
        for (key,name,field) in [("Hideg","Hideg Polgárháború",hideg),("Orangyal","Légy az Őrangyalom",legy)] {
            field.stringValue = name+"   ·   "+String(done.filter{$0.book==key}.count)+" / "+String(items.filter{$0.book==key}.count)+" átirat"
        }
        model.stringValue = "Modell és visszamérés   ·   \(state.files) / \(items.count) fájl"
        current.stringValue = finished ? "vegso/szoveg/RIPORT.md" : active.isEmpty ? "Várakozás a következő eredményre" : active
        current.toolTip = current.stringValue
    } catch {
        status.stringValue = "●  A tanítás adatai nem elérhetők"
        status.textColor = .systemOrange
        bar.doubleValue = 0
        for field in [summary,hideg,legy,model,current] { field.stringValue = "" }
        summary.stringValue = "Moth Worm · újrapróbálás 15 mp múlva"
    }
}
refresh()
Timer.scheduledTimer(withTimeInterval:15,repeats:true) { _ in refresh() }
window.makeKeyAndOrderFront(nil)
app.activate(ignoringOtherApps:true)
app.run()
