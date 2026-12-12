package shop.orders;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/orders")
public class OrderController {
    @GetMapping("/{id}")
    public String get(@PathVariable String id) {
        return id;
    }

    @PostMapping
    public String create() {
        return "";
    }

    @RequestMapping(value = "/search", method = RequestMethod.GET)
    public String search() {
        return "";
    }
}
