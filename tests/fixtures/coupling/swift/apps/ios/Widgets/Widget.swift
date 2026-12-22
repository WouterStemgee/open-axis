import SwiftUI

// Another folder of the project is another module: CartView is not visible here.
struct CartWidget: View {
    var body: some View { CartView(cart: Cart()) }
}
