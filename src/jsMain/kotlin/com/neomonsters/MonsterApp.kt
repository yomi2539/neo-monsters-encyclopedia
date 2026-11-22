package com.neomonsters

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import com.neomonsters.anim.AssetCache
import com.neomonsters.anim.fetchJson
import com.neomonsters.data.Catalog
import com.neomonsters.data.CatalogEntry
import com.neomonsters.data.FactionInfo
import com.neomonsters.i18n.I18n
import com.neomonsters.i18n.Lang
import com.neomonsters.i18n.t
import com.neomonsters.ui.AppTheme
import com.neomonsters.ui.HtmlSpan
import com.neomonsters.ui.MonsterIndex
import com.neomonsters.ui.SafeImg
import kotlinx.browser.document
import kotlinx.browser.window
import org.jetbrains.compose.web.dom.A
import org.jetbrains.compose.web.dom.B
import org.jetbrains.compose.web.dom.Button
import org.jetbrains.compose.web.dom.Div
import org.jetbrains.compose.web.dom.Footer
import org.jetbrains.compose.web.dom.Header
import org.jetbrains.compose.web.dom.Img
import org.jetbrains.compose.web.dom.Main
import org.jetbrains.compose.web.dom.P
import org.jetbrains.compose.web.dom.Span
import org.jetbrains.compose.web.dom.Text

internal const val PER_PAGE_DEFAULT = 48

/** One evolution line: the pedia slots that share a name stem. */
internal class Species(val stem: String, val forms: List<CatalogEntry>) {
    /** Cards open on the FINAL form — that is the one players recognise. */
    var current: Int by mutableStateOf(forms.size - 1)
    val currentForm: CatalogEntry get() = forms[current]
}

internal object CatalogState {
    var loaded by mutableStateOf(false)
    var failed by mutableStateOf<String?>(null)
    var entries by mutableStateOf<List<CatalogEntry>>(emptyList())
    var statMax by mutableStateOf<Map<String, Double>>(emptyMap())
    var factions by mutableStateOf<List<FactionInfo>>(emptyList())
    var species by mutableStateOf<List<Species>>(emptyList())

    private var loading = false

    suspend fun ensureLoaded() {
        if (loaded || loading) return
        loading = true
        try {
            val cat = fetchJson("catalog.json", Catalog.serializer())
            entries = cat.entries
            statMax = cat.statMax
            factions = cat.factions
            MonsterIndex.build(cat.entries)
            val stemRe = Regex("\\d+$")
            val grouped = LinkedHashMap<String, MutableList<CatalogEntry>>()
            for (e in cat.entries.sortedBy { it.dex }) {
                // Secret-skill variants (Fishsoldierking04) are forms of their
                // base entry, not a separate evolution stage or list card.
                if (e.variantOf != null) continue
                grouped.getOrPut(e.id.replace(stemRe, "")) { mutableListOf() }.add(e)
            }
            species = grouped.map { (stem, forms) -> Species(stem, forms) }
            loaded = true
        } catch (e: Throwable) {
            failed = e.toString()
        } finally {
            loading = false
        }
    }
}

internal val assets = AssetCache()

/** Per-monster art shared by list cards and the detail page. */
internal fun findEntry(id: String): CatalogEntry? {
    val direct = CatalogState.entries.firstOrNull { it.id == id }
    if (direct != null) return direct
    val stem = id.replace(Regex("\\d+$"), "")
    return CatalogState.species.firstOrNull { it.stem == stem }?.currentForm
}

/**
 * Game's GameTypes.StarsGetInt (decompiled from libil2cpp.so): converts the raw
 * Monsters.xml `stars` float into the displayed 0..7 rarity rating.
 */
internal fun starsGetInt(raw: Double): Int = when {
    raw < 4.0 -> 0
    raw < 4.9 -> 1
    raw < 5.5 -> 2
    raw < 5.85 -> 3
    raw < 6.85 -> 4
    raw < 7.6 -> 5
    raw < 9.0 -> 6
    else -> 7
}

private val HIDDEN_IDS = setOf(
     "hydrangeaghostpurple","mummygirl","watergoddess","whitegirl"
)

internal fun isHidden(entry: CatalogEntry): Boolean =
    entry.id.lowercase().replace(Regex("\\d+$"), "") in HIDDEN_IDS

internal fun shouldShowHidden(): Boolean {
    val search = window.location.search
    val hash = window.location.hash
    return search.contains("debug") || hash.contains("debug")
}

// ------------------------------------------------------------------ icons

/** Inline game element crest; empty when the entry has no element. */
@Composable
internal fun ElementIcon(id: String?) {
    val key = id?.lowercase() ?: return
    Img(src = "assets/elements/$key.png", alt = "") {
        classes("el-icon")
        attr("loading", "lazy")
    }
}

/** Inline game tribe/type sigil; empty when absent. */
@Composable
internal fun TribeIcon(id: String?) {
    val key = id?.lowercase() ?: return
    Img(src = "assets/tribes/$key.png", alt = "") {
        classes("tribe-icon")
        attr("loading", "lazy")
    }
}

/** Inline game stat sigil (sword/shield/heart/wing). */
@Composable
internal fun StatIcon(key: String) {
    val name = when (key) {
        "HP" -> "hp"
        "Attack" -> "attack"
        "Defense" -> "defense"
        "Speed" -> "speed"
        else -> return
    }
    Img(src = "assets/stats/$name.png", alt = "") {
        classes("stat-icon")
    }
}

@Composable
internal fun MonsterIcon(id: String) {
    val key = id.lowercase()
    SafeImg(src = "assets/monster-icons/$key.png", alt = "") {
        classes("monster-icon")
        attr("loading", "lazy")
    }
}

/** Style Cube (风格晶体) badge for style-variant (时装) monsters. */
@Composable
internal fun StyleCubeIcon() {
    Img(src = "assets/style/stylecube.png", alt = "") {
        classes("stylecube-icon")
        attr("loading", "lazy")
    }
}

/** Star row: filled/empty game rarity stars up to `total` (min filled). */
@Composable
internal fun StarRow(filled: Int, total: Int, cls: String = "star-row") {
    // Every form of a line that ends in a 7★ uses the rainbow (blue) star art,
    // pre-evolutions included, matching the in-game monster cell.
    val rainbow = total >= 7 || filled >= 7
    val fillSrc = if (rainbow) "rainbow" else "rarity"
    val emptySrc = if (rainbow) "rainbow-empty" else "rarity-empty"
    val n = total.coerceIn(filled, 7)
    if (n <= 0) return
    Span(attrs = {
        // cls may carry several classes ("star-row detail"); pass them as separate tokens
        classes(cls.split(" ").filter { it.isNotEmpty() })
    }) {
        for (i in 0 until n) {
            val kind = if (i < filled) fillSrc else emptySrc
            Img(src = "assets/stars/$kind.png", alt = "") {
                classes("star-icon")
                attr("loading", "lazy")
            }
        }
    }
}

// ------------------------------------------------------------------ shell

@Composable
private fun LangSwitch() {
    var open by remember { mutableStateOf(false) }
    var hostEl by remember { mutableStateOf<org.w3c.dom.HTMLElement?>(null) }
    val cur = I18n.lang

    DisposableEffect(open) {
        if (!open) {
            onDispose { }
        } else {
            val handler: (org.w3c.dom.events.Event) -> Unit = { e ->
                val target = e.target as? org.w3c.dom.Node
                val host = hostEl
                if (host == null || target == null || !host.contains(target)) open = false
            }
            document.addEventListener("click", handler)
            onDispose { document.removeEventListener("click", handler) }
        }
    }

    Span(attrs = { classes("lang-switch") }) {
        DisposableEffect(Unit) {
            hostEl = scopeElement
            onDispose { hostEl = null }
        }
        Button(attrs = {
            classes("lang-switch-trigger")
            attr("type", "button")
            attr("aria-haspopup", "true")
            attr("aria-expanded", open.toString())
            onClick { open = !open }
        }) {
            HtmlSpan(LANG_GLOBE_SVG)
            Span(attrs = { classes("lang-current") }) { Text(cur.label) }
        }
        if (open) {
            Div(attrs = { classes("lang-switch-dropdown") }) {
                Lang.entries.forEach { l ->
                    val on = l == cur
                    Button(attrs = {
                        classes(listOfNotNull("lang-item", if (on) "on" else null).filterNotNull())
                        attr("data-lang", l.code)
                        onClick {
                            open = false
                            I18n.setLang(l)
                        }
                    }) { Text(l.label) }
                }
            }
        }
    }
}

@Composable
private fun ThemeSwitch() {
    val light = AppTheme.isLight
    DisposableEffect(light) {
        AppTheme.applyToDom()
        onDispose { }
    }
    Span(attrs = { classes("theme-switch") }) {
        Button(attrs = {
            classes("theme-toggle")
            attr("type", "button")
            attr("role", "switch")
            attr("aria-checked", light.toString())
            onClick { AppTheme.toggle() }
        }) {
            HtmlSpan(if (light) THEME_SUN_SVG else THEME_MOON_SVG)
            Span(attrs = { classes("theme-knob") }) { }
        }
    }
}

private const val THEME_SUN_SVG =
    "<svg viewBox=\"0 -960 960 960\" width=\"14\" height=\"14\" aria-hidden=\"true\"><path fill=\"currentColor\" d=\"M480-280q-83 0-141.5-58.5T280-480q0-83 58.5-141.5T480-680q83 0 141.5 58.5T680-480q0 83-58.5 141.5T480-280ZM200-440H40v-80h160v80Zm720 0H760v-80h160v80ZM440-760v-160h80v160h-80Zm0 720v-160h80v160h-80ZM256-650l-101-93 57-59 96 100-52 52Zm492 496-96-100 52-52 101 93-57 59Zm-59-511 93-101 59 57-100 96-52-52ZM154-212l93-101 52 52-100 96-59-57Z\"/></svg>"

private const val THEME_MOON_SVG =
    "<svg viewBox=\"0 -960 960 960\" width=\"14\" height=\"14\" aria-hidden=\"true\"><path fill=\"currentColor\" d=\"M480-120q-150 0-255-105T120-480q0-150 105-255t255-105q14 0 27.5 1t26.5 3q-41 29-65.5 75.5T439-659q0 90 63 153t153 63q53 0 99.5-24.5T830-532q8 13 1.5 27.5T800-480q0 150-105 255T480-120Z\"/></svg>"

private const val LANG_GLOBE_SVG =
    "<svg class=\"lang-icon\" viewBox=\"0 -960 960 960\" width=\"18\" height=\"18\" aria-hidden=\"true\"><path fill=\"currentColor\" d=\"M480-80q-83 0-156-31.5T197-197q-54-54-85-127.5T80-482q0-83 31-156.5T197-765q54-54 127-84.5T480-880q83 0 156 30.5T763-765q54 54 85 126.5T880-482q0 83-31 157.5T763-197q-54 54-127 85.5T480-80Zm0-82q35-36 58.5-82.5T577-331H384q14 60 37.5 108t58.5 85Zm-85-12q-25-38-43-82t-30-99H172q38 71 88 111.5T395-150Zm171-1q72-23 129.5-69T788-331H639q-13 54-30.5 98T566-151ZM152-391h159q-3-27-3.5-48.5T307-482q0-25 1-44.5t4-43.5H152q-7 24-9.5 43t-2.5 45q0 26 2.5 46.5T152-391Zm221 0h215q4-31 5-50.5t1-40.5q0-20-1-38.5t-5-49.5H373q-4 31-5 49.5t-1 38.5q0 21 1 40.5t5 50.5Zm275 0h160q7-24 9.5-44.5T820-482q0-26-2.5-45t-9.5-43H649q3 35 4 53.5t1 34.5q0 22-1.5 41.5T648-391Zm-10-239h150q-33-69-90.5-115T565-810q25 37 42.5 80T638-630Zm-254 0h194q-11-53-37-102.5T480-820q-32 27-54 71t-42 119Zm-212 0h151q11-54 28-96.5t43-82.5q-75 19-131 64t-91 115Z\"/></svg>"

@Composable
fun MonsterApp() {
    var hash by remember { mutableStateOf(window.location.hash) }
    DisposableEffect(Unit) {
        val onHash: (org.w3c.dom.events.Event) -> Unit = { hash = window.location.hash }
        window.addEventListener("hashchange", onHash)
        onDispose { window.removeEventListener("hashchange", onHash) }
    }

    LaunchedEffect(Unit) { CatalogState.ensureLoaded() }

    if (!CatalogState.loaded) {
        if (CatalogState.failed != null) {
            P(attrs = { classes("muted"); style { property("padding", "24px") } }) {
                Text("LOAD FAILED: ${CatalogState.failed}")
            }
        } else {
            P(attrs = { classes("muted"); style { property("padding", "24px") } }) { Text("…") }
        }
        return
    }

    val route = hash.removePrefix("#")
    val monsterId = if (route.startsWith("/m/")) route.removePrefix("/m/").ifEmpty { null } else null

    Div(attrs = { classes("site-shell") }) {
        Header(attrs = { classes("topbar") }) {
            A(attrs = {
                classes("brand-lockup")
                attr("href", "#/")
            }) {
                Img(src = "app_icon.png", alt = "Neo Monsters") { classes("brand-mark") }
                Div {
                    HtmlSpan("<strong>${t("app.title")}</strong>")
                    Span { Text(t("app.subtitle")) }
                }
            }
            Div(attrs = { classes("top-stats") }) {
                Span {
                    Text(t("stat.records"))
                    B { Text(CatalogState.entries.size.toString()) }
                }
                Span {
                    Text(t("stat.artLocal"))
                    B { Text(CatalogState.entries.count { it.hasArt }.toString()) }
                }
            }
            Div(attrs = { classes("top-controls") }) {
                ThemeSwitch()
                LangSwitch()
            }
        }
        Main {
            when {
                monsterId != null -> DetailPage(monsterId)
                else -> ListPage()
            }
        }
        Footer {
            Span { Text(t("footer.left")) }
        }
    }
}
