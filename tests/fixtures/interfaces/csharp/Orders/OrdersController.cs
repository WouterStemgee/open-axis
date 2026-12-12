using Microsoft.AspNetCore.Mvc;

namespace Shop.Orders;

[ApiController]
[Route("api/[controller]")]
public class OrdersController : ControllerBase
{
    [HttpGet("{id:int}")]
    public string Get(int id) => id.ToString();

    [HttpPost]
    public string Create() => "";
}
