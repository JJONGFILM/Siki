import SikiCore
import SwiftUI

@main
struct SikiIOSApp: App {
    @StateObject private var model = SikiAppModel()

    var body: some Scene {
        WindowGroup {
            ContentView(model: model)
                .preferredColorScheme(.light)
                .onOpenURL { url in
                    if let payload = SikiPairingPayload.parse(url.absoluteString) {
                        Task { await model.applyPairing(payload) }
                    }
                }
        }
    }
}
