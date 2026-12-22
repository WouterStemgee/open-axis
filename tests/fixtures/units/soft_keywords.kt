package shop

@Module(parts = [])
class Shop
@Inject
internal constructor(
    private val bank: Bank,
    val size: Int,
) : Place() {
    var level = 1
        private set

    fun open(name: String) {
        val item = bank.item(name)
        set(name, item.copy(amount = 1))
        if (get(name, 0) > 1) {
            open("shop")
        }
        open.close()
    }

    fun wait(open: Page, retry: suspend (Int) -> Boolean): Boolean {
        val suspend = open.pause()
        suspend.resume("done")
        return retry(1)
    }

    fun sound(animal: Animal): String = when (animal) {
        is Dog if animal.barks && animal.awake -> "woof"
        is Cat -> "meow"
        else -> ""
    }

    protected abstract fun close()
}
