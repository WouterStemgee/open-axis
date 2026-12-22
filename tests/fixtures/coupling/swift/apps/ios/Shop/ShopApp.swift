import SwiftUI

@main
struct ShopApp: App {
    var body: some Scene {
        WindowGroup { CartView(cart: Cart()) }
    }
}
