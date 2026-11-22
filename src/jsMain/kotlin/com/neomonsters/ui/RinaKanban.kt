package com.neomonsters.ui

import androidx.compose.runtime.Composable
import org.jetbrains.compose.web.dom.Div
import org.jetbrains.compose.web.dom.Img

private const val RINA_WEBP = "assets/kanban/VDayRina.webp"

/** 首页标题右侧静态半身像：只露上半身，无对话、不遮挡阅读。 */
@Composable
fun RinaHero() {
    Div(attrs = { classes("hero-rina") }) {
        Img(src = RINA_WEBP, alt = "Rina") {
            classes("hero-rina__img")
            attr("loading", "eager")
            attr("decoding", "async")
        }
    }
}
