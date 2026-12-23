// The Artwork Feeds window. All file and GitHub work is done by app.py.
import SwiftUI

struct Feed: Decodable, Identifiable, Hashable { let id, name, link: String; let count, target: Int }
struct Work: Decodable, Identifiable { let url, caption, thumb: String; var favorite: Bool; var id: String { url } }
struct Reply: Decodable {
    let id: Int
    var feeds: [Feed]?
    var works: [Work]?
    var sync, job: String?
    var busy: Bool?
    var new: [String]?
}

@MainActor final class Store: ObservableObject {
    @Published var feeds: [Feed] = []
    @Published var works: [Work] = []
    @Published var sync = "Starting…"
    @Published var job = ""
    @Published var busy = false
    @Published var fresh: Set<String> = []
    @Published var selected = "mixed"

    let process = Process()
    private let input = Pipe(), output = Pipe()
    private var waiting: [Int: (Reply) -> Void] = [:]
    private var buffer = Data()
    private var next = 0

    init() {
        let info = Bundle.main.infoDictionary!
        process.executableURL = URL(fileURLWithPath: info["Python"] as! String)
        process.arguments = [info["Script"] as! String]
        process.environment = ProcessInfo.processInfo.environment.merging(["PATH": info["Path"] as! String]) { $1 }
        process.standardInput = input
        process.standardOutput = output
        output.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil; return }
            DispatchQueue.main.async { self.receive(data) }
        }
        do { try process.run() } catch { sync = "Could not start Python: \(error.localizedDescription)" }
        refresh()
        load()
        Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { _ in
            Task { @MainActor in self.refresh() }
        }
    }

    private func receive(_ data: Data) {
        buffer.append(data)
        while let end = buffer.firstIndex(of: 10) {
            let line = buffer[buffer.startIndex..<end]
            buffer = Data(buffer[buffer.index(after: end)...])
            if let reply = try? JSONDecoder().decode(Reply.self, from: line) {
                waiting.removeValue(forKey: reply.id)?(reply)
            }
        }
    }

    private func send(_ request: [String: Any], _ done: @escaping (Reply) -> Void) {
        guard process.isRunning else { sync = "The background process stopped. Quit and open the app again."; return }
        next += 1
        waiting[next] = done
        var body = request
        body["id"] = next
        var line = try! JSONSerialization.data(withJSONObject: body)
        line.append(10)
        input.fileHandleForWriting.write(line)
    }

    private func apply(_ reply: Reply) {
        let wasBusy = busy
        if let feeds = reply.feeds { self.feeds = feeds }
        sync = reply.sync ?? sync
        job = reply.job ?? job
        busy = reply.busy ?? false
        fresh = Set(reply.new ?? [])
        if wasBusy && !busy { load() }
    }

    func refresh() { send(["cmd": "state"]) { self.apply($0) } }

    func load() {
        let feed = selected
        send(["cmd": "feed", "feed": feed]) { if feed == self.selected { self.works = $0.works ?? [] } }
    }

    func command(_ name: String, _ extra: [String: Any] = [:], reload: Bool = false) {
        send(extra.merging(["cmd": name]) { $1 }) {
            self.apply($0)
            if reload { self.load() }
        }
    }

    func star(_ work: Work) {
        if let i = works.firstIndex(where: { $0.url == work.url }) { works[i].favorite.toggle() }
        command("favorite", ["url": work.url, "on": !work.favorite], reload: selected == "favorites")
    }

    func close() {
        try? input.fileHandleForWriting.close()  // app.py publishes pending changes, then exits
    }
}

let thumbnails = NSCache<NSString, NSImage>()

struct Thumbnail: View {
    let address: String
    @State private var image: NSImage?
    @State private var failed = false

    var body: some View {
        ZStack {
            Color.black
            if let image { Image(nsImage: image).resizable().scaledToFit() }
            else if failed { Image(systemName: "photo.badge.exclamationmark").foregroundStyle(.white) }
            else { ProgressView().controlSize(.small) }
        }
        .frame(height: 170)
        .environment(\.colorScheme, .dark)  // keeps the spinner visible on black
        .task(id: address) {
            if let saved = thumbnails.object(forKey: address as NSString) { image = saved; return }
            image = nil
            failed = false
            guard let url = URL(string: address), let (data, response) = try? await URLSession.shared.data(from: url)
            else { failed = !Task.isCancelled; return }
            if let status = (response as? HTTPURLResponse)?.statusCode, status != 200 {
                URLCache.shared.removeCachedResponse(for: URLRequest(url: url))  // ask again next time
                failed = true
                return
            }
            guard let source = CGImageSourceCreateWithData(data as CFData, nil),
                  let small = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                      kCGImageSourceCreateThumbnailFromImageAlways: true,
                      kCGImageSourceThumbnailMaxPixelSize: 600] as CFDictionary)
            else { failed = !Task.isCancelled; return }
            let result = NSImage(cgImage: small, size: .zero)
            thumbnails.setObject(result, forKey: address as NSString)
            image = result
        }
    }
}

struct ContentView: View {
    @ObservedObject var store: Store
    @State private var search = ""
    @State private var removing: Work?

    var shown: [Work] {
        let found = search.isEmpty ? store.works : store.works.filter { $0.caption.localizedStandardContains(search) }
        return found.filter { store.fresh.contains($0.url) } + found.filter { !store.fresh.contains($0.url) }
    }
    var feed: Feed? { store.feeds.first { $0.id == store.selected } }

    var body: some View {
        NavigationSplitView {
            List(store.feeds, selection: Binding(
                get: { Optional(store.selected) },
                set: { if let id = $0 { store.selected = id; store.works = []; search = ""; store.load() } })) { feed in
                HStack {
                    Text(feed.name)
                    Spacer()
                    Text("\(feed.count)").foregroundStyle(.secondary)
                }
                .tag(feed.id)
                .contextMenu { Button("Copy Link") { copy(feed.link) } }
            }
            .navigationSplitViewColumnWidth(min: 200, ideal: 240)
            .safeAreaInset(edge: .bottom) {
                Text(store.sync).font(.caption).foregroundStyle(.secondary).padding(8)
            }
        } detail: {
            VStack(spacing: 0) {
                if let feed {
                    HStack {
                        Text(feed.link).font(.callout.monospaced()).textSelection(.enabled)
                            .lineLimit(1).truncationMode(.middle)
                        Button("Copy Link") { copy(feed.link) }
                    }
                    .padding(10)
                }
                if !store.job.isEmpty { Text(store.job).font(.callout).padding(.bottom, 6) }
                ScrollView {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 240), spacing: 14)], spacing: 14) {
                        ForEach(shown) { work in card(work) }
                    }
                    .padding(14)
                }
                .id(store.selected)
            }
            .navigationTitle(feed.map { "\($0.name) (\($0.count))" } ?? "Artwork Feeds")
            .searchable(text: $search, prompt: "Titles and artists")
            .toolbar {
                if let feed, feed.target > 0 {
                    Button("Add More from Museums", systemImage: "plus") { store.command("topup", ["feed": feed.id]) }
                        .disabled(store.busy || feed.count >= feed.target)
                        .help(feed.count >= feed.target ? "This feed is full" : "Fill back up to \(feed.target)")
                }
                Button("Undo Last Change", systemImage: "arrow.uturn.backward") { store.command("undo", reload: true) }
                    .help("Undo the last change made in this app")
                Button("Sync Now", systemImage: "arrow.triangle.2.circlepath") { store.command("sync") }
                    .help("Save to GitHub now")
            }
        }
        .confirmationDialog("Remove from every feed?", isPresented: Binding(
            get: { removing != nil }, set: { if !$0 { removing = nil } }), presenting: removing) { work in
            Button("Remove", role: .destructive) {
                store.works.removeAll { $0.url == work.url }
                store.command("remove", ["url": work.url])
            }
        } message: { Text($0.caption) }
        .frame(minWidth: 800, minHeight: 550)
    }

    func card(_ work: Work) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Thumbnail(address: work.thumb)
                .onTapGesture(count: 2) { if let url = URL(string: work.url) { NSWorkspace.shared.open(url) } }
            HStack(alignment: .top) {
                Text(work.caption).font(.callout).lineLimit(2, reservesSpace: true)
                Spacer()
                Button { store.star(work) } label: {
                    Image(systemName: work.favorite ? "star.fill" : "star")
                        .foregroundStyle(work.favorite ? Color.yellow : Color.secondary)
                }
                .help("Favorite")
                if store.selected != "favorites" {
                    Button { removing = work } label: { Image(systemName: "trash") }
                        .help("Remove from every feed")
                }
            }
            .buttonStyle(.borderless)
        }
        .padding(6)
        .overlay(RoundedRectangle(cornerRadius: 6).stroke(.green, lineWidth: store.fresh.contains(work.url) ? 3 : 0))
    }

    func copy(_ text: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }
}

// Quitting waits for the last changes to reach GitHub.
final class AppDelegate: NSObject, NSApplicationDelegate {
    var store: Store?
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let store = MainActor.assumeIsolated({ self.store }) else { return .terminateNow }
        MainActor.assumeIsolated {
            store.close()
            let process = store.process
            DispatchQueue.global().async {
                process.waitUntilExit()
                DispatchQueue.main.async { sender.reply(toApplicationShouldTerminate: true) }
            }
        }
        return .terminateLater
    }
}

@main struct ArtworkFeedsApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @StateObject private var store = Store()

    var body: some Scene {
        Window("Artwork Feeds", id: "main") {
            ContentView(store: store).onAppear { delegate.store = store }
        }
    }
}
