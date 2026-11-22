package com.neomonsters

import com.neomonsters.ui.AppTheme
import kotlinx.browser.document
import kotlinx.browser.window
import org.jetbrains.compose.web.renderComposable
import org.w3c.dom.DocumentReadyState
import org.w3c.dom.HTMLElement
import org.w3c.dom.LOADING

fun main() {
    AppTheme.applyInitial()
    val bootstrap: () -> Unit = {
        val root = document.getElementById("app") as? HTMLElement ?: error("Missing #app root")
        renderComposable(root) {
            MonsterApp()
        }
    }
    if (document.readyState == DocumentReadyState.LOADING) {
        window.addEventListener("DOMContentLoaded") { bootstrap() }
    } else {
        bootstrap()
    }
}
