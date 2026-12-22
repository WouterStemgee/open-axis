using System.Collections.Generic;

namespace Shop;

public record Line(string Sku, int Count);

public class Cart
{
    private readonly List<Line> _lines = new();
    private string? _note;

    public int Limit { get; set; } = 10;

    public bool IsEmpty => _lines.Count == 0;

    public string? Note
    {
        get => _note;
        set
        {
            if (value?.Length < 0) throw new System.ArgumentException("note");
            _note = value;
        }
    }

    public Line this[int index]
    {
        get { return _lines[index]; }
    }

    // Seven parameters, after a setter with a comparison in it.
    public void Move(int a, int b, int c, int d, int e, int f, int g)
    {
        string? first = null;
        int? second = _note?.Length;
        _note = first ?? second?.ToString();
    }

    public T Find<T>(string sku, Dictionary<string, List<T>> index, T fallback) where T : class
    {
        foreach (var item in index[sku])
        {
            if (item is not null)
            {
                return item;
            }
        }
        return fallback;
    }

    public string Folder(bool shared)
    {
        var root = @"C:\carts\";
        // A comment that the string above does not hold, "quoted".
        if (shared)
        {
            root = $@"{root}shared\";
        }

        return root;
    }

    public int Price(Line line, params int[] discounts)
    {
        int Reduce(int price)
        {
            for (var i = 0; i < discounts.Length; i++) price -= discounts[i];
            return price;
        }

        var kind = line.Sku switch
        {
            "food" => 6,
            "book" or "paper" => 12,
            _ => 21,
        };
        switch (kind)
        {
            case 6:
                return Reduce(kind);
            case 12 when line.Count > 1 && _note != null:
                goto case 6;
            default:
                return kind;
        }
    }

    public static Cart operator +(Cart left, Cart right) => left;
}

public interface IPricing
{
    int Price(Line line);

    int Double(Line line) => 2 * Price(line);
}
