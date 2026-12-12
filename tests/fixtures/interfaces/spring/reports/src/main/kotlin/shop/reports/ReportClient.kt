package shop.reports

import org.springframework.web.reactive.function.client.WebClient

class ReportClient(private val client: WebClient) {
    fun search() = client.get().uri("/api/orders/search").retrieve()
}
