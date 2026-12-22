package shop

typealias Rule = (Int, Int) -> Int

class Report(private val lines: List<Int>) {
    constructor(first: Int, second: Int) : this(listOf(first, second)) {
        println("two")
    }

    var title: String? = null
        get() = field ?: "untitled"
        set(value) {
            if (value != null && value.length > 80) return
            field = value
        }

    var total = 0
        private set

    // A lambda with a named parameter belongs to the function around it.
    fun print(prefix: String, width: Int, log: (String) -> Unit): Int {
        lines.forEach { line -> log(prefix + line) }
        val sum = lines.fold(0) { acc, line ->
            if (line > width) acc else acc + line
        }
        lines.mapIndexed { (index, line) -> index + line }
        return sum
    }

    fun other(a: Int, b: Int, c: Int): Int {
        return a
    }
}

fun String.pad(width: Int, fill: Char = ' '): String {
    var padded = this
    while (padded.length < width) {
        padded += fill
    }
    return padded
}

fun <T : Any> List<T>.pick(rule: Rule, vararg more: T): T? = firstOrNull { it in more }

fun Int.band(): String = when {
    this < 10 -> "low"
    this < 20 || this == 42 -> "middle"
    else -> "high"
}

interface Shape {
    fun area(): Double

    fun describe(unit: String): String {
        return "${area()} $unit"
    }
}

suspend fun load(name: String, retry: suspend (Int, String) -> Boolean): Shape? {
    val found = object : Shape {
        override fun area() = 1.0
    }
    try {
        return if (retry(1, name)) found else null
    } catch (error: IllegalStateException) {
        return null
    }
}
