package com.neomonsters

import androidx.compose.runtime.*
import com.neomonsters.anim.LoadedMonster
import com.neomonsters.anim.drawMonster
import com.neomonsters.i18n.I18n
import com.neomonsters.i18n.Lang
import com.neomonsters.i18n.t
import com.neomonsters.ui.HtmlSpan
import com.neomonsters.ui.RinaHero
import com.neomonsters.ui.Terms
import com.neomonsters.ui.navigateMonster
import kotlinx.browser.window
import org.jetbrains.compose.web.attributes.InputType
import org.jetbrains.compose.web.dom.*
import org.w3c.dom.CanvasRenderingContext2D
import org.w3c.dom.HTMLCanvasElement
import org.w3c.dom.HTMLInputElement

/** Persistent list filter/sort state so it survives navigation to detail. */
internal object ListState {
    var query by mutableStateOf("")
    var element by mutableStateOf<String?>(null)
    var tribe by mutableStateOf<String?>(null)
    var faction by mutableStateOf<String?>(null)
    var stars by mutableStateOf<Int?>(null)
    var sortBy by mutableStateOf("dex")
    var sortDesc by mutableStateOf(false)
    var page by mutableStateOf(0)
    var perPage by mutableStateOf(PER_PAGE_DEFAULT)

    /** Window scroll Y saved when leaving the list, restored on return. */
    var savedScrollY: Double = 0.0

    fun reset() {
        query = ""
        element = null
        tribe = null
        faction = null
        stars = null
        sortBy = "dex"
        sortDesc = false
        page = 0
        savedScrollY = 0.0
    }
}

private val zh: Boolean get() = I18n.lang == Lang.ZH

private data class FilteredSlice(
    val list: List<Species>,
    val total: Int,
    val pages: Int,
    val page: Int
)

private fun filteredList(): FilteredSlice {
    val q = ListState.query.trim().lowercase()
    val matched = CatalogState.species.filter { sp ->
        val finalStars = starsGetInt(sp.forms.last().stars)
        (ListState.stars == null || finalStars == ListState.stars) &&
            sp.forms.any { f ->
                (q.isEmpty() || f.name.lowercase().contains(q) || f.nameEn.lowercase().contains(q) ||
                    f.id.lowercase().contains(q) || f.dex.toString() == q) &&
                    (ListState.element == null || f.element == ListState.element) &&
                    (ListState.tribe == null || f.tribe == ListState.tribe) &&
                    (ListState.faction == null ||
                        (if (ListState.faction == "__none") f.faction == null else f.faction == ListState.faction)) &&
                    (!isHidden(f) || shouldShowHidden())
            }
    }
    val sorted: List<Species> = when (ListState.sortBy) {
        "cost" -> matched.sortedByDescending { it.currentForm.cost ?: 0 }
        "stars" -> matched.sortedByDescending { it.currentForm.stars }
        "name" -> matched.sortedBy { it.currentForm.displayName(zh) }
        else -> matched.sortedBy { it.forms.first().dex }
    }.let { if (ListState.sortDesc) it.reversed() else it }
    val total = sorted.size
    val pages = maxOf(1, (total + ListState.perPage - 1) / ListState.perPage)
    val page = ListState.page.coerceIn(0, pages - 1)
    return FilteredSlice(sorted.drop(page * ListState.perPage).take(ListState.perPage), total, pages, page)
}

@Composable
internal fun ListPage() {
    LaunchedEffect(Unit) {
        val y = ListState.savedScrollY
        if (y > 0.0) {
            window.requestAnimationFrame {
                window.scrollTo(0.0, y)
            }
        }
    }

    val slice = filteredList()
    val factions = CatalogState.factions

    Section(attrs = { classes("hero-strip") }) {
        Div {
            P(attrs = { classes("eyebrow") }) { Text(t("hero.eyebrow")) }
            H1 {
                Text(t("hero.title1"))
                Text(" ")
                Em { Text(t("hero.title2")) }
            }
            P(attrs = { classes("lede") }) { Text(t("hero.lede")) }
        }
        Div(attrs = { classes("hero-side") }) {
            RinaHero()
            Div(attrs = { classes("hero-seal") }) {
                HtmlSpan("<span>${t("hero.sealTop")}</span>")
                HtmlSpan("<strong>${CatalogState.entries.size}</strong>")
                HtmlSpan("<small>${t("hero.sealBottom")}</small>")
            }
        }
    }

    Section(attrs = { classes("toolbar") }) {
        SearchBox()
        FilterSelect(
            label = t("toolbar.tribe"),
            icon = ICON_TRIBE,
            value = ListState.tribe ?: "",
            onPick = { ListState.tribe = it.ifEmpty { null }; ListState.page = 0 }
        ) {
            Option("") { Text(t("filter.all")) }
            Terms.tribes.forEach { tr ->
                Option(tr) { Text(Terms.tribe(tr, zh)) }
            }
        }
        FilterSelect(
            label = t("toolbar.faction"),
            icon = ICON_FACTION,
            value = ListState.faction ?: "",
            onPick = { ListState.faction = it.ifEmpty { null }; ListState.page = 0 }
        ) {
            Option("") { Text(t("filter.all")) }
            Option("__none") { Text(t("faction.none")) }
            factions.sortedBy { it.displayName(zh) }.forEach { fa ->
                Option(fa.id) { Text(fa.displayName(zh)) }
            }
        }
        FilterSelect(
            label = t("toolbar.rarity"),
            icon = ICON_STAR,
            value = ListState.stars?.toString() ?: "",
            onPick = { ListState.stars = it.toIntOrNull(); ListState.page = 0 }
        ) {
            Option("") { Text(t("filter.all")) }
            for (s in 0..7) {
                Option(s.toString()) { Text("★ $s") }
            }
        }
        Span(attrs = { classes("filter-field", "sort-field") }) {
            Button(attrs = {
                classes("filter-label", "sort-dir")
                attr("type", "button")
                attr("aria-pressed", ListState.sortDesc.toString())
                onClick { ListState.sortDesc = !ListState.sortDesc; ListState.page = 0 }
            }) {
                HtmlSpan(ICON_SORT)
                Text(t("toolbar.sort"))
                Text(if (ListState.sortDesc) " ↓" else " ↑")
            }
            Select(attrs = {
                classes("select-box")
                onChange { ListState.sortBy = it.value ?: "dex"; ListState.page = 0 }
            }) {
                DisposableEffect(ListState.sortBy) {
                    scopeElement.value = ListState.sortBy
                    onDispose { }
                }
                Option("dex") { Text(t("sort.dex")) }
                Option("cost") { Text(t("sort.cost")) }
                Option("stars") { Text(t("sort.rarity")) }
                Option("name") { Text(t("sort.name")) }
            }
        }
        Div(attrs = { classes("result-count") }) {
            Span { Text(slice.total.toString()) }
            Text(" " + t("count.species"))
        }
    }

    // element chips
    Div(attrs = { classes("chip-row") }) {
        Span(attrs = { classes("chip-row-label") }) { Text(t("toolbar.element")) }
        ElementChip(value = null, label = t("filter.all"), on = ListState.element == null) {
            ListState.element = null; ListState.page = 0
        }
        Terms.elements.forEach { el ->
            ElementChip(
                value = el,
                label = Terms.element(el, zh),
                on = ListState.element == el
            ) {
                ListState.element = el; ListState.page = 0
            }
        }
    }

    Section(attrs = { classes("catalog-panel") }) {
        Div(attrs = { classes("section-heading") }) {
            Span { Text(t("section.records")) }
            I { }
            Small { Text(t("section.selectHint")) }
        }
        if (slice.list.isEmpty()) {
            Div(attrs = { classes("empty-state") }) {
                StrongText(t("empty.title"))
                Span { Text(t("empty.body")) }
                Button(attrs = {
                    attr("type", "button")
                    onClick { ListState.reset() }
                }) { Text(t("empty.reset")) }
            }
        } else {
            Div(attrs = { classes("monster-grid") }) {
                slice.list.forEach { sp ->
                    key(sp) { MonsterCard(sp) }
                }
            }
            if (slice.pages > 1) {
                PagerBar(slice.page, slice.pages)
            }
        }
    }
}

@Composable
private fun StrongText(text: String) {
    HtmlSpan("<strong>${text}</strong>")
}

@Composable
private fun SearchBox() {
    Label(attrs = { classes("search-box") }) {
        Span { Text("⌕") }
        Input(type = InputType.Text, attrs = {
            attr("id", "q")
            attr("placeholder", t("search.placeholder"))
            value(ListState.query)
            // IME rule: ALWAYS sync state on every input event, including
            // mid-composition ones. Compose Web backfeeds value() after each
            // input; if state stays stale (guarded/skipped) the backfeed writes
            // the stale string and the browser aborts the IME composition.
            // Syncing every keystroke makes the backfeed a no-op. See
            // JetBrains/compose-jb#1169. Live-filtering pinyin mid-flight is
            // harmless (it just narrows as you type).
            onInput { e ->
                ListState.query = e.value
                ListState.page = 0
            }
            addEventListener("compositionend") { e ->
                // Backup for IMEs that commit without a trailing input event.
                val v = (e.target as? HTMLInputElement)?.value ?: return@addEventListener
                ListState.query = v
                ListState.page = 0
            }
        })
        if (ListState.query.isNotEmpty()) {
            Button(attrs = {
                classes("clear-button")
                attr("type", "button")
                onClick {
                    ListState.query = ""
                    ListState.page = 0
                }
            }) { Text("×") }
        }
    }
}

@Composable
private fun FilterSelect(
    label: String,
    icon: String,
    value: String,
    onPick: (String) -> Unit,
    options: @Composable () -> Unit
) {
    Label(attrs = { classes("filter-field") }) {
        Span(attrs = { classes("filter-label") }) {
            HtmlSpan(icon)
            Text(label)
        }
        Select(attrs = {
            classes("select-box")
            onChange { onPick(it.value ?: "") }
        }) {
            // A <select> keeps its selection as DOM state, which compose-web does
            // not restore. Sync the persisted filter back onto the element so a
            // remounted toolbar (detail -> back) shows the filter that is active.
            DisposableEffect(value) {
                scopeElement.value = value
                onDispose { }
            }
            options()
        }
    }
}

@Composable
private fun ElementChip(value: String?, label: String, on: Boolean, onClick: () -> Unit) {
    Button(attrs = {
        classes(listOfNotNull("chip", if (on) "on" else null))
        attr("data-element", value ?: "")
        onClick { onClick() }
    }) {
        if (value != null) ElementIcon(value)
        Text(label)
    }
}

@Composable
private fun PagerBar(page: Int, pages: Int) {
    val sizes = listOf(24, 48, 96, 192)
    Div(attrs = { classes("pager") }) {
        Button(attrs = {
            attr("id", "prev")
            if (page == 0) attr("disabled", "")
            onClick { if (page > 0) ListState.page = page - 1 }
        }) { Text(t("page.prev")) }
        Span(attrs = { classes("pager-pos") }) {
            Text("${page + 1} ${t("page.of")} $pages")
        }
        Button(attrs = {
            attr("id", "next")
            if (page >= pages - 1) attr("disabled", "")
            onClick { if (page < pages - 1) ListState.page = page + 1 }
        }) { Text(t("page.next")) }
        Label(attrs = { classes("pager-size") }) {
            Text(t("page.perPage"))
            Select(attrs = {
                classes("select-box")
                onChange {
                    ListState.perPage = it.value?.toIntOrNull() ?: PER_PAGE_DEFAULT
                    ListState.page = 0
                }
            }) {
                DisposableEffect(ListState.perPage) {
                    scopeElement.value = ListState.perPage.toString()
                    onDispose { }
                }
                sizes.forEach { s ->
                    Option(s.toString()) { Text(s.toString()) }
                }
            }
        }
    }
}

@Composable
private fun MonsterCard(sp: Species) {
    val form = sp.currentForm
    var visible by remember { mutableStateOf(false) }
    var canvasEl by remember { mutableStateOf<HTMLCanvasElement?>(null) }
    var loadedId by remember { mutableStateOf<String?>(null) }
    var loadedArt by remember { mutableStateOf<LoadedMonster?>(null) }

    LaunchedEffect(visible, form.id) {
        if (!visible) return@LaunchedEffect
        if (loadedId == form.id) return@LaunchedEffect
        loadedArt = if (form.hasArt) assets.get(form) else null
        loadedId = form.id
    }

    LaunchedEffect(loadedArt, canvasEl, sp.current) {
        if (loadedId != form.id) return@LaunchedEffect
        val m = loadedArt ?: return@LaunchedEffect
        val canvas = canvasEl ?: return@LaunchedEffect
        val ctx = canvas.getContext("2d") as CanvasRenderingContext2D
        drawMonster(ctx, m, m.restPose, m.bounds, canvas.width.toDouble(), canvas.height.toDouble())
    }

    val tabs = if (sp.forms.size > 1) sp.forms.indices.toList() else emptyList()
    val maxStars = starsGetInt(sp.forms.maxOfOrNull { it.stars } ?: form.stars)

    Div(attrs = {
        classes(listOfNotNull("monster-card", if (!form.hasArt) "card-offline" else null))
        attr("data-id", form.id)
        onClick {
            ListState.savedScrollY = window.scrollY
            navigateMonster(sp.currentForm.id)
        }
    }) {
        Span(attrs = { classes("portrait-wrap") }) {
            DisposableEffect(Unit) {
                val el = scopeElement
                com.neomonsters.ui.observeTile(el) { visible = true }
                onDispose { com.neomonsters.ui.unobserveTile(el) }
            }
            Canvas(attrs = {
                attr("width", "240")
                attr("height", "240")
            }) {
                DisposableEffect(Unit) {
                    canvasEl = scopeElement
                    onDispose { canvasEl = null }
                }
            }
            if (!form.hasArt) {
                Span(attrs = {
                    classes("no-art")
                }) {
                    HtmlSpan(t("art.offline"))
                }
            }
            if (tabs.isNotEmpty()) {
                Span(attrs = { classes("stage-tabs") }) {
                    tabs.forEach { i ->
                        I(attrs = {
                            attr("data-form", i.toString())
                            if (i == sp.current) classes("active")
                            onClick { e ->
                                e.stopPropagation()
                                if (i in sp.forms.indices) sp.current = i
                            }
                        }) { Text((i + 1).toString()) }
                    }
                }
            }
            Span(attrs = { classes("dex-tag") }) { Text("#${form.dex}") }
        }
        Span(attrs = { classes("card-meta") }) {
            B { Text(form.displayName(zh)) }
            Small {
                ElementIcon(form.element)
                Text(" " + Terms.element(form.element, zh))
                Text(" · ")
                TribeIcon(form.tribe)
                Text(" " + Terms.tribe(form.tribe, zh))
                if (!form.faction.isNullOrBlank()) {
                    Text(" · " + Terms.faction(form.faction, zh, CatalogState.factions))
                }
            }
            StarRow(starsGetInt(form.stars), maxStars)
        }
    }
}

// inline icons used by the toolbar filter fields
private const val ICON_TRIBE =
    "<svg viewBox=\"0 -960 960 960\" width=\"14\" height=\"14\" aria-hidden=\"true\"><path fill=\"currentColor\" d=\"m261-526 220-354 220 354H261ZM706-80q-74 0-124-50t-50-124q0-74 50-124t124-50q74 0 124 50t50 124q0 74-50 124T706-80Zm-586-25v-304h304v304H120Zm586.08-35Q754-140 787-173.08q33-33.09 33-81Q820-302 786.92-335q-33.09-33-81-33Q658-368 625-334.92q-33 33.09-33 81Q592-206 625.08-173q33.09 33 81 33ZM180-165h184v-184H180v184Zm189-421h224L481-767 369-586Zm112 0ZM364-349Zm342 95Z\"/></svg>"
private const val ICON_FACTION =
    "<svg viewBox=\"0 -960 960 960\" width=\"14\" height=\"14\" aria-hidden=\"true\"><path fill=\"currentColor\" d=\"M200-120v-680h343l19 86h238v370H544l-18.93-85H260v309h-60Zm300-452Zm95 168h145v-250H511l-19-86H260v251h316l19 85Z\"/></svg>"
private const val ICON_STAR =
    "<svg viewBox=\"0 -960 960 960\" width=\"14\" height=\"14\" aria-hidden=\"true\"><path fill=\"currentColor\" d=\"m323-245 157-94 157 95-42-178 138-120-182-16-71-168-71 167-182 16 138 120-42 178Zm-90 125 65-281L80-590l288-25 112-265 112 265 288 25-218 189 65 281-247-149-247 149Zm247-355Z\"/></svg>"
private const val ICON_SORT =
    "<svg viewBox=\"0 -960 960 960\" width=\"14\" height=\"14\" aria-hidden=\"true\"><path fill=\"currentColor\" d=\"M120-240v-60h240v60H120Zm0-210v-60h480v60H120Zm0-210v-60h720v60H120Z\"/></svg>"
