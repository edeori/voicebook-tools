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
    var number = 1
    while true {
      let version = number == 1 ? name : "\(name) (\(number))"
      let folder = root.appendingPathComponent(version, isDirectory: true)
      let song = folder.appendingPathComponent(version + ".song")
      let edl = folder.appendingPathComponent(version + ".edl.json")
      if !FileManager.default.fileExists(atPath: song.path)
          && !FileManager.default.fileExists(atPath: edl.path) {
        return song
      }
      number += 1
    }
  }
}
