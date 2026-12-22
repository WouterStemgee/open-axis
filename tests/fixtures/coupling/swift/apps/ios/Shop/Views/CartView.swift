import SwiftUI

struct Cart {
    @Clamped var count = 0
}

struct CartView: View {
    let cart: Cart
    var body: some View { Text("CartView") }
}
