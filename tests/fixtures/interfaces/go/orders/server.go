package orders

import "net/http"

func Routes(mux *http.ServeMux) {
	mux.HandleFunc("GET /orders/{id}", get)
	mux.HandleFunc("/orders", list)
}
