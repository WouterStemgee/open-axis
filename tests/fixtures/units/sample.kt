package shop

// A comment line.
class Account(private val owner: String) {
    private var balance = 0

    fun withdraw(amount: Int, force: Boolean): Int {
        if (amount <= 0 || (amount > balance && !force)) {
            throw IllegalArgumentException("invalid amount")
        }
        balance -= amount
        return balance
    }
}

fun classify(values: List<Int>): String {
    var big = 0
    for (value in values) {
        if (value > 100) big += 2 else if (value > 10) big += 1
    }
    return if (big > 3) "many" else "few"
}

// Expression bodies end where Kotlin ends them: at a line break after a complete expression.
class Receipt(private val total: Int) {
    private fun json(): String = "{"
        .plus(total)
        .plus("}")

    override fun toString() = "Receipt"

    companion object {
        fun parse(text: String): Int {
            if (text.isEmpty()) return 0
            return text.length
        }
    }
}

fun verdict(score: Int, strict: Boolean): String {
    fun or(fallback: String): String = when {
        strict -> "strict"
        else -> fallback
    }
    return when (score) {
        0 -> or("none")
        1 -> or("one")
        else -> "many"
    }
}

fun sign(value: Int) =
    if (value > 0)
        "positive"
    else
        "not positive"
