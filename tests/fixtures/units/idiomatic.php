<?php

namespace Shop;

interface HasArea
{
    public function area(): float;
}

abstract class Shape implements HasArea
{
    use Loggable;

    public const KIND = Shape::class;

    private ?string $name = null;

    abstract public function sides(): int;

    public function __construct(private readonly ?Store $store = null, protected int $edge = 1)
    {
    }

    public function scale(int $a, int $b, ?int $c, int|string $d, float ...$rest): ?float
    {
        if ($a > 1 && $b > 1) {
            return $this->store?->factor ?? 1.0;
        }
        return null;
    }

    public function kind(int $sides): string
    {
        return match (true) {
            $sides === 3 => 'triangle',
            $sides === 4, $sides === 5 => 'some',
            default => 'many',
        };
    }

    public static function sum(array $shapes, string $text = 'a, $b'): float
    {
        $areas = array_map(function (Shape $shape) {
            return $shape->name ? $shape->area() : 0;
        }, $shapes);
        $visible = array_filter($areas, fn ($area) => $area > 0);
        foreach ($visible as $area) {
            $text .= <<<EOT
                function hidden($area) {
                }
                EOT;
        }
        return array_sum($visible) ?: 0.0;
    }
}

enum Suit: string
{
    case Hearts = 'H';

    case Spades = 'S';

    public function label(): string
    {
        return ucfirst($this->name);
    }
}

$route = function (string $path) {
    if ($path === '' or $path === '/') {
        return 'home';
    }
    return $path;
};
