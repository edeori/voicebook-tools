import Foundation

struct AutoCutDestination {
  let book: URL
  let title: String

  init(source: URL, projectTitle: String) {
    var folder = source.deletingLastPathComponent()
    if folder.lastPathComponent.lowercased() == "rx" {
      folder.deleteLastPathComponent()
    } else if folder.lastPathComponent.lowercased() == "media" {
      folder.deleteLastPathComponent()
      if folder.lastPathComponent == folder.deletingLastPathComponent().lastPathComponent {
        folder.deleteLastPathComponent()
      }
    }
    book = folder
    let name = projectTitle.trimmingCharacters(in: .whitespacesAndNewlines)
    title = name.isEmpty || name == "Untitled Project" ? folder.lastPathComponent : name
  }

  static func output(in root: URL, title: String) -> URL? {
    var name = title.trimmingCharacters(in: .whitespacesAndNewlines)
    if name.lowercased().hasSuffix(".song") { name = String(name.dropLast(5)) }
    guard !name.isEmpty, !name.hasPrefix("."), !name.contains("/"), !name.contains(":"),
          !["rx", "serpent tongue"].contains(name.lowercased()) else { return nil }
    let folder = root.appendingPathComponent(name, isDirectory: true)
    let files = FileManager.default
    if files.fileExists(atPath: folder.path) {
      guard let entries = try? files.contentsOfDirectory(atPath: folder.path),
            !entries.contains(where: { $0.lowercased().hasSuffix(".song") }),
            !files.fileExists(atPath: folder.appendingPathComponent(name + ".edl.json").path),
            !files.fileExists(atPath: folder.appendingPathComponent("Voicebook/" + name + ".edl.json").path)
      else { return nil }
    }
    return folder.appendingPathComponent(name + ".song")
  }
}
