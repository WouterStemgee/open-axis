package shop.gateway;

import org.springframework.cloud.openfeign.FeignClient;
import org.springframework.web.bind.annotation.*;

@FeignClient(name = "orders", path = "/api/orders")
public interface OrdersApi {
    @GetMapping("/{id}")
    String get(@PathVariable("id") String id);
}
