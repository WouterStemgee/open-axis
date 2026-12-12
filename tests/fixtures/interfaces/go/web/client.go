package web

import (
	"fmt"
	"net/http"
)

func Order(base string, id int) (*http.Response, error) {
	return http.Get(fmt.Sprintf("%s/orders/%d", base, id))
}

func Users() (*http.Response, error) {
	return http.Get("http://users:8080/v1/users/7")
}

func NewUser() (*http.Request, error) {
	return http.NewRequest(http.MethodPost, "http://users:8080/v1/users", nil)
}

func List() (*http.Response, error) {
	return http.Get("http://orders/orders")
}
