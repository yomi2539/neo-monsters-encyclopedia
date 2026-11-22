package com.neomonsters.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.browser.document
import kotlinx.browser.localStorage
import kotlinx.browser.window

enum class AppThemeMode(val code: String) {
    DARK("dark"),
    LIGHT("light");

    companion object {
        fun from(code: String?): AppThemeMode =
            entries.firstOrNull { it.code == code } ?: DARK
    }
}

/**
 * 白天 / 黑夜主题状态：当前深色为默认（保持现有视觉不变）。
 * 持久化到 localStorage (`nm.theme`)，通过 `<html data-theme>` 驱动 CSS 变量切换。
 */
object AppTheme {
    private const val STORAGE_KEY = "nm.theme"
    private const val ATTR = "data-theme"

    private fun initialMode(): AppThemeMode {
        val stored = runCatching { localStorage.getItem(STORAGE_KEY) }.getOrNull()
            ?.takeIf { it.isNotBlank() }
            ?.let { AppThemeMode.from(it) }
        if (stored != null) return stored
        // 无历史选择时跟随系统，拿不到则保持深色（当前主题）。
        val prefersLight = runCatching {
            window.matchMedia("(prefers-color-scheme: light)").matches
        }.getOrNull() ?: false
        return if (prefersLight) AppThemeMode.LIGHT else AppThemeMode.DARK
    }

    /** 仅决定首屏 HTML 内联脚本的默认值；真正的状态以 [mode] 为准。 */
    fun initialCode(): String = initialMode().code

    var mode: AppThemeMode by mutableStateOf(initialMode())
        private set

    val isLight: Boolean get() = mode == AppThemeMode.LIGHT

    fun applyToDom() {
        runCatching {
            document.documentElement?.setAttribute(ATTR, mode.code)
        }
        // 同步给非 Compose 的首屏脚本 / 调试用。
        runCatching {
            window.asDynamic().__nmTheme = mode.code
        }
    }

    fun setMode(next: AppThemeMode) {
        if (next == mode) {
            applyToDom()
            return
        }
        mode = next
        runCatching { localStorage.setItem(STORAGE_KEY, next.code) }
        applyToDom()
    }

    fun toggle() {
        setMode(if (mode == AppThemeMode.DARK) AppThemeMode.LIGHT else AppThemeMode.DARK)
    }

    /** 应用启动时调用一次，避免首屏闪烁后状态与 DOM 不一致。 */
    fun applyInitial() {
        // 重新读取一次存储，确保多标签页 / 内联脚本写入的值生效。
        val stored = runCatching { localStorage.getItem(STORAGE_KEY) }.getOrNull()
            ?.takeIf { it.isNotBlank() }
        if (stored != null) mode = AppThemeMode.from(stored)
        applyToDom()
    }
}
