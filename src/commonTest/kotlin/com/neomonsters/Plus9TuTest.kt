package com.neomonsters

import kotlin.test.Test
import kotlin.test.assertEquals

class Plus9TuTest {
    /**
     * The game applies the +9 skill bonus as:
     *   PercentScale(tu, -3/17) = tu / (1 + 3/17) = tu * 17/20
     * and then casts the float to int (truncation), finally clamping to >= 1.
     * Kotlin's roundToInt() turned 50 -> 42.5 into 43; the game shows 42.
     */
    @Test
    fun truncatesLikeTheGame() {
        val expected = mapOf(
            1 to 1,
            5 to 4,
            10 to 8,
            30 to 25,
            40 to 34,
            50 to 42,
            60 to 51,
            70 to 59,
            80 to 68,
            90 to 76,
            100 to 85,
            110 to 93,
            120 to 102,
            130 to 110,
            150 to 127,
            160 to 136,
            180 to 153,
            200 to 170,
            220 to 187,
            250 to 212,
            300 to 255,
            800 to 680,
        )
        for ((tu, want) in expected) {
            assertEquals(want, plus9Tu(tu), "+9 TU for $tu")
        }
    }
}
