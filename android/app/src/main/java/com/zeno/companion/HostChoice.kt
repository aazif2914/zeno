package com.zeno.companion

/** Persist only the destination. Tokens and chats remain in separate encrypted stores. */
internal class HostChoice(private val read: () -> Boolean, private val save: (Boolean) -> Boolean) {
    fun <T> restore(open: (Boolean) -> T): Pair<Boolean,T>? = runCatching {
        val away = read()
        away to open(away)
    }.getOrNull()

    fun <T> select(away: Boolean, open: (Boolean) -> T): T? = runCatching {
        val next = open(away)
        if (save(away)) next else null
    }.getOrNull()
}
