using System.Net.Http;
using System.Threading.Tasks;

namespace Shop.Billing;

public class OrdersClient
{
    private readonly HttpClient _http;

    public OrdersClient(HttpClient http) => _http = http;

    public Task<string> Get(int id) => _http.GetStringAsync($"api/orders/{id}");

    public Task<HttpResponseMessage> Create() => _http.PostAsync("api/orders", null);

    public Task<string> Ping() => _http.GetStringAsync("/ping");
}
