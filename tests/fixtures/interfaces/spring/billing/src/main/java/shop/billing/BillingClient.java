package shop.billing;

import org.springframework.web.client.RestTemplate;

public class BillingClient {
    private final RestTemplate restTemplate = new RestTemplate();

    public String order(String id) {
        return restTemplate.getForObject("http://orders:8080/api/orders/{id}", String.class, id);
    }

    public String create() {
        return restTemplate.postForObject("http://orders:8080/api/orders", null, String.class);
    }

    public String external() {
        return restTemplate.getForObject("https://api.example.com/api/orders/1", String.class);
    }
}
