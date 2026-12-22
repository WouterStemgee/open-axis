using Shop.Core;

namespace Shop.App;

public class SystemClock : Clock, IClock
{
    private readonly List<Order> _orders = new List<Order>();
    private readonly Repository<Order> _repository = new Repository<Order>();

    public int Now() => Send(Status);  // the inherited field, not the enum
    public bool Sells(object item) => item is Order;
    public void Register(Services services) => services.Add<IClock, SystemClock>();
}
