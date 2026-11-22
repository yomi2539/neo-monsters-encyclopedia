package com.neomonsters

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import com.neomonsters.anim.LoadedMonster
import com.neomonsters.anim.drawMonster
import com.neomonsters.anim.poseAt
import com.neomonsters.data.AssetBundles
import com.neomonsters.data.CatalogEntry
import com.neomonsters.data.MemberEntry
import com.neomonsters.data.PediaDetail
import com.neomonsters.data.Skill
import com.neomonsters.i18n.I18n
import com.neomonsters.i18n.Lang
import com.neomonsters.i18n.t
import com.neomonsters.ui.HtmlSpan
import com.neomonsters.ui.Overlay
import com.neomonsters.ui.RawHtml
import com.neomonsters.ui.RichHtml
import com.neomonsters.ui.Terms
import com.neomonsters.ui.enrichSkillMarkup
import com.neomonsters.ui.gameMarkupToHtml
import com.neomonsters.ui.navigateMonster
import kotlinx.browser.window
import kotlinx.coroutines.delay
import org.jetbrains.compose.web.dom.A
import org.jetbrains.compose.web.dom.B
import org.jetbrains.compose.web.dom.Button
import org.jetbrains.compose.web.dom.Canvas
import org.jetbrains.compose.web.dom.DDescription
import org.jetbrains.compose.web.dom.DList
import org.jetbrains.compose.web.dom.DTerm
import org.jetbrains.compose.web.dom.Div
import org.jetbrains.compose.web.dom.Em
import org.jetbrains.compose.web.dom.H1
import org.jetbrains.compose.web.dom.I
import org.jetbrains.compose.web.dom.Input
import org.jetbrains.compose.web.dom.Label
import org.jetbrains.compose.web.dom.P
import org.jetbrains.compose.web.dom.Section
import org.jetbrains.compose.web.dom.Small
import org.jetbrains.compose.web.dom.Span
import org.jetbrains.compose.web.dom.Text
import org.w3c.dom.CanvasRenderingContext2D
import org.w3c.dom.HTMLCanvasElement
import org.jetbrains.compose.web.attributes.InputType
import kotlin.math.roundToInt
import kotlin.time.Duration.Companion.milliseconds

/** Material Symbols "view_cozy": a compact all-forms/gallery overview icon. */
private const val ICON_FORMS_OVERVIEW =
    "<svg viewBox=\"0 -960 960 960\" width=\"16\" height=\"16\" aria-hidden=\"true\"><path fill=\"currentColor\" d=\"M340-540H200q-33 0-56.5-23.5T120-620v-140q0-33 23.5-56.5T200-840h140q33 0 56.5 23.5T420-760v140q0 33-23.5 56.5T340-540Zm-140-80h140v-140H200v140Zm140 500H200q-33 0-56.5-23.5T120-200v-140q0-33 23.5-56.5T200-420h140q33 0 56.5 23.5T420-340v140q0 33-23.5 56.5T340-120Zm-140-80h140v-140H200v140Zm560-340H620q-33 0-56.5-23.5T540-620v-140q0-33 23.5-56.5T620-840h140q33 0 56.5 23.5T840-760v140q0 33-23.5 56.5T760-540Zm-140-80h140v-140H620v140Zm140 500H620q-33 0-56.5-23.5T540-200v-140q0-33 23.5-56.5T620-420h140q33 0 56.5 23.5T840-340v140q0 33-23.5 56.5T760-120Zm-140-80h140v-140H620v140ZM340-620Zm0 280Zm280-280Zm0 280Z\"/></svg>"

/**
 * Backing-store size shared by the detail portrait and the forms overview.
 * The CSS box decides how big the portrait is on screen; drawing every canvas
 * at this same size makes the overview frame and magnify each form exactly like
 * the detail page, and the browser only has to downscale the bitmap (never blow
 * a 300px canvas up to 600+ device pixels, which is what made it look soft).
 */
internal const val PORTRAIT_CANVAS_SIZE = 720

@Composable
internal fun DetailPage(id: String) {
    val entry = findEntry(id)
    if (entry == null) {
        Section(attrs = { classes("catalog-panel") }) {
            Div(attrs = { classes("empty-state") }) {
                HtmlSpan("<strong>${t("detail.notFound")}</strong>")
                A(attrs = {
                    classes("back-link")
                    attr("href", "#/")
                }) { Text(t("detail.back")) }
            }
        }
        return
    }
    if (entry.id != id) {
        LaunchedEffect(entry.id) { navigateMonster(entry.id) }
        return
    }
    DetailContent(entry)
}

internal const val PLUS9_KEY = "nm.plus9"

/** 觉醒判定：换算7星（raw>=9.0）即觉醒，强制+9且不可关闭。 */
internal fun isAwakened7(stars: Double): Boolean = starsGetInt(stars) >= 7

/**
 * 原版+9技能TU折算（Monster.PowerupBonusScalor(haste=true)）：
 *   scalor = -3/17
 *   Utils.PercentScale(tu, scalor) = tu / (1 - scalor) = tu * 17/20
 * 游戏随后直接 (int) 截断（不是四舍五入），最低 1TU。
 * 例：50 -> 42.5 -> 42（而非 round 的 43）。
 */
internal fun plus9Tu(tu: Int): Int = ((tu * 17) / 20).coerceAtLeast(1)

internal fun loadPlus9Pref(): Boolean =
    runCatching { kotlinx.browser.localStorage.getItem(PLUS9_KEY) == "1" }.getOrNull() ?: false

internal fun savePlus9Pref(on: Boolean) {
    runCatching {
        if (on) kotlinx.browser.localStorage.setItem(PLUS9_KEY, "1")
        else kotlinx.browser.localStorage.removeItem(PLUS9_KEY)
    }
}

@Composable
private fun DetailContent(entry: CatalogEntry) {
    val stem = entry.id.replace(Regex("\\d+$"), "")
    // 只在切换到不同种系时回到顶部；同一种系内切换形态（EvoRow）
    // 保持上次滚动位置，避免在移动端被强制打断阅读。
    LaunchedEffect(stem) {
        window.scrollTo(0.0, 0.0)
    }

    val zh = I18n.lang == Lang.ZH
    // Secret-skill variants are skill forms of their base entry, not stages.
    val line = (CatalogState.species.firstOrNull { it.stem == stem }?.forms ?: listOf(entry))
        .filter { it.variantOf == null }

    var detail by remember(entry.id) { mutableStateOf<PediaDetail?>(null) }
    LaunchedEffect(entry.id) {
        detail = runCatching {
            AssetBundles.loadShard(entry.shard).pedia[entry.id]
        }.getOrNull()
    }

    // Same-slot forms (e.g. Dreadmoth green/purple/red/yellow) share one pedia
    // entry but can change element, stats and art. The tab strip below the
    // skills heading selects the form, and the whole detail header follows it.
    val forms = remember(detail, I18n.lang.code, entry.id) {
        slotFormsFor(entry, detail, I18n.lang == Lang.ZH)
    }
    var selectedForm by remember(entry.id) { mutableStateOf<String?>(null) }
    val activeMember = selectedForm?.takeIf { forms?.members?.contains(it) == true }
        ?: forms?.defaultMember
    val activeForm = activeMember?.let { detail?.memberEntries?.get(it) }
    // A form without its own downloaded art keeps showing the canonical art.
    val shownEntry = activeForm?.takeIf { it.hasArt }?.toCatalogEntry() ?: entry

    val lineIds = line.map { it.id }.toSet()
    // The overview also lists the current entry's other forms (same-slot
    // colours and secret-skill variants) so it can follow the selected tab.
    val extraForms = detail?.memberEntries?.values
        ?.map { it.toCatalogEntry() }
        ?.filter { it.id !in lineIds }
        .orEmpty()
    // Highlight the selected form in the evolution row and overview. A secret
    // form is not a stage, so the row falls back to its base entry.
    val lineCurrentId = activeMember?.takeIf { it in lineIds } ?: entry.variantOf ?: entry.id
    val overviewCurrentId = activeMember?.takeIf { id ->
        id in lineIds || extraForms.any { it.id == id }
    } ?: entry.id

    var monster by remember(entry.id, shownEntry.id) { mutableStateOf<LoadedMonster?>(null) }
    var canvasEl by remember(entry.id) { mutableStateOf<HTMLCanvasElement?>(null) }
    var attackMode by remember(entry.id) { mutableStateOf(false) }

    LaunchedEffect(shownEntry.id) {
        attackMode = false
        monster = if (shownEntry.hasArt) assets.get(shownEntry) else null
    }

    // animation loop (idle, or one attack pass then back to idle)
    LaunchedEffect(monster, attackMode, canvasEl) {
        val m = monster ?: return@LaunchedEffect
        val canvas = canvasEl ?: return@LaunchedEffect
        if (attackMode && m.attack == null) {
            attackMode = false
            return@LaunchedEffect
        }
        val clip = if (attackMode) m.attack else m.idle
        val once = attackMode
        val ctx = canvas.getContext("2d") as CanvasRenderingContext2D
        val start = window.performance.now()
        while (true) {
            val elapsed = (window.performance.now() - start) / 1000.0
            if (once && clip != null && elapsed >= clip.duration) {
                attackMode = false
                break
            }
            val time = if (clip != null && clip.duration > 0.0) elapsed % clip.duration else 0.0
            drawMonster(ctx, m, poseAt(m, time, clip), m.bounds, canvas.width.toDouble(), canvas.height.toDouble())
            delay(16.milliseconds)
        }
    }

    var loreOpen by remember(entry.id) { mutableStateOf(false) }
    var analysisOpen by remember(entry.id) { mutableStateOf(false) }
    var formsOverviewOpen by remember(entry.id) { mutableStateOf(false) }

    val shownElement = activeForm?.element ?: entry.element
    val shownTribe = activeForm?.tribe ?: entry.tribe
    val shownCost = activeForm?.cost ?: entry.cost
    val shownStars = activeForm?.stars?.takeIf { it > 0.0 } ?: entry.stars
    val shownStyle = activeForm?.style ?: entry.style

    val awakened = isAwakened7(shownStars)
    val preAwakened = !awakened && line.any { isAwakened7(it.stars) }
    val locked = awakened || preAwakened
    var plus9 by remember(entry.id) { mutableStateOf(awakened || (!preAwakened && loadPlus9Pref())) }

    A(attrs = {
        classes("back-link")
        attr("href", "#/")
    }) { Text("← " + t("detail.back")) }

    if (isHidden(entry)) {
        Div(attrs = { classes("unreleased-banner") }) {
            Text(t("detail.unreleased"))
        }
    }

    Section(attrs = { classes("detail-page") }) {
        Div(attrs = { classes("detail-art") }) {
            Div(attrs = { classes(listOfNotNull("detail-portrait", Terms.elementClass(shownElement))) }) {
                if (shownEntry.hasArt) {
                    Canvas(attrs = {
                        attr("width", PORTRAIT_CANVAS_SIZE.toString())
                        attr("height", PORTRAIT_CANVAS_SIZE.toString())
                        attr("id", "detail-canvas")
                    }) {
                        // Keyed by entry: when the detail switches to another form of the same
                        // species (evo links / hash change) the subtree is reused, and remember(entry.id)
                        // above resets canvasEl to null. Re-run the capture so the animation loop
                        // keeps a live reference instead of stalling on the old frame.
                        DisposableEffect(shownEntry.id) {
                            canvasEl = scopeElement
                            onDispose { canvasEl = null }
                        }
                    }
                } else {
                    Div(attrs = { classes("detail-placeholder") }) {
                        HtmlSpan(t("art.offline"))
                    }
                }
                Span(attrs = { classes("portrait-label") }) { Text("#${entry.dex}") }
            }
            if (shownEntry.hasArt) {
                Div(attrs = { classes("clip-buttons") }) {
                    Button(attrs = {
                        attr("type", "button")
                        attr("id", "btn-attack")
                        if (shownEntry.attack == null) attr("disabled", "")
                        onClick {
                            if (shownEntry.attack != null) attackMode = true
                        }
                    }) { Text(t("detail.playAttack")) }
                }
            }
        }
        Div(attrs = { classes("detail-info") }) {
            Div(attrs = { classes("detail-title-row") }) {
                MonsterIcon(entry.id)
                Div {
                    P(attrs = { classes("eyebrow") }) { Text("${t("detail.record")} #${entry.dex}") }
                    H1 {
                        Text(entry.displayName(zh))
                        if (shownStyle) StyleCubeIcon()
                    }
                    P(attrs = { classes("detail-alt") }) {
                        Text(entry.nameEn.ifEmpty { entry.name })
                    }
                }
            }
            Div(attrs = { classes("badge-row") }) {
                Span(attrs = { classes(listOfNotNull("badge", Terms.elementClass(shownElement))) }) {
                    ElementIcon(shownElement)
                    Text(" " + Terms.element(shownElement, zh))
                }
                Span(attrs = { classes("badge") }) {
                    TribeIcon(shownTribe)
                    Text(" " + Terms.tribe(shownTribe, zh))
                }
                if (!entry.faction.isNullOrBlank()) {
                    Span(attrs = { classes("badge") }) {
                        Text(Terms.faction(entry.faction, zh, CatalogState.factions))
                    }
                }
                Span(attrs = { classes("badge") }) {
                    Text(t("detail.cost", "value" to (shownCost?.toString() ?: "—")))
                }
                Span(attrs = { classes("badge", "badge-stars") }) {
                    StarRow(starsGetInt(shownStars), starsGetInt(line.last().stars), cls = "star-row detail")
                }
            }
            StatsBlock(entry, detail, activeForm)
            Div(attrs = { classes("detail-rule") })
            Div(attrs = { classes("section-heading") }) {
                Span { Text(t("detail.skills")) }
                Span(attrs = { classes("plus9-wrap") }) {
                    Input(type = InputType.Checkbox, attrs = {
                        attr("id", "plus9-box")
                        classes("plus9-checkbox")
                        checked(plus9)
                        if (locked) {
                            attr("disabled", "")
                        } else {
                            onChange {
                                plus9 = !plus9
                                savePlus9Pref(plus9)
                            }
                        }
                    })
                    Label(attrs = {
                        attr("for", "plus9-box")
                        classes("plus9-label")
                    }) {
                        Text(t("detail.plus9"))
                    }
                }
                I { }
            }
            SkillsBlock(
                detail = detail,
                plus9 = plus9,
                awakened = awakened,
                forms = forms,
                activeMember = activeMember,
                onSelectMember = { selectedForm = it }
            )
            LoreAnalysisBlock(entry, detail, loreOpen, analysisOpen,
                onLoreOpen = { loreOpen = true },
                onAnalysisOpen = { analysisOpen = true })
            if (line.size > 1) {
                Div(attrs = { classes("detail-rule") })
                Div(attrs = { classes("section-heading") }) {
                    Span { Text(t("detail.evolution")) }
                    Button(attrs = {
                        classes("forms-overview-icon-btn")
                        attr("type", "button")
                        onClick { formsOverviewOpen = true }
                    }) {
                        HtmlSpan(ICON_FORMS_OVERVIEW)
                    }
                    I { }
                }
                EvoRow(line, lineCurrentId)
            }
        }
    }

    if (loreOpen) {
        val loreText = detail?.lore?.let { it[I18n.lang.code] ?: it["zh"] ?: it["en"] } ?: ""
        if (loreText.isNotBlank()) {
            DetailTextModal(
                title = t("detail.lore"),
                bodyHtml = "<div class=\"lore-text\">${gameMarkupToHtml(loreText)}</div>",
                onClose = { loreOpen = false }
            )
        } else {
            LaunchedEffect(Unit) { loreOpen = false }
        }
    }
    if (analysisOpen) {
        val analysisMap = detail?.analysis ?: emptyMap()
        val analysisText = analysisMap[I18n.lang.code] ?: analysisMap["en"] ?: analysisMap["zh"]
        if (!analysisText.isNullOrBlank()) {
            val badge = if (zh && analysisMap.containsKey("en") && !analysisMap.containsKey("zh")) {
                "<span class=\"analysis-badge\">EN</span>"
            } else ""
            DetailTextModal(
                title = t("detail.analysis"),
                bodyHtml = "<div class=\"analysis-text\">$badge${gameMarkupToHtml(analysisText)}</div>",
                onClose = { analysisOpen = false }
            )
        } else {
            LaunchedEffect(Unit) { analysisOpen = false }
        }
    }
    if (formsOverviewOpen) {
        FormsOverviewModal(
            line = line,
            extraForms = extraForms,
            labels = forms?.labels ?: emptyMap(),
            currentId = overviewCurrentId,
            onClose = { formsOverviewOpen = false }
        )
    }
}

@Composable
private fun StatsBlock(entry: CatalogEntry, detail: PediaDetail?, form: MemberEntry?) {
    val zh = I18n.lang == Lang.ZH
    // Same-slot forms can swap statType and base stats, so prefer the selected
    // form's values and fall back to the pedia entry's canonical ones.
    val statType = form?.statType ?: detail?.statType
    val rootStats = form?.rootStats?.takeIf { it.isNotEmpty() } ?: detail?.rootStats
    val element = form?.element ?: entry.element
    DList(attrs = { classes("data-list") }) {
        DetailRow(t("detail.recordId"), entry.id)
        statType?.let { DetailRow(t("detail.statType"), Terms.statType(it, zh)) }
        // base stats as horizontal proportional bars, original-game style
        val baseStats = listOf("HP", "Attack", "Defense", "Speed")
        Div(attrs = { classes("stat-section") }) {
            Div(attrs = { classes("section-heading") }) {
                Span { Text(t("detail.baseStats")) }
                I { }
            }
            Div(attrs = { classes(listOfNotNull("stat-bars", Terms.elementClass(element))) }) {
                for (key in baseStats) {
                    val raw = rootStats?.get(key)
                        ?: rootStats?.get(if (key == "HP") "MaxHP" else key)
                    val max = CatalogState.statMax[key] ?: 0.0
                    StatBar(Terms.statName(key, zh), raw, max, key, showPercent = key == "Speed")
                }
            }
        }
        val members = detail?.members ?: emptyList()
        if (members.size > 1) {
            DetailRow(t("detail.slotForms"), members.joinToString(" / "))
        }
        entry.artId?.takeIf { it != entry.id }?.let { DetailRow(t("detail.artFrom"), it) }
        DetailRow(t("detail.parts"), entry.parts.toString())
    }
}

@Composable
private fun DetailRow(label: String, value: String) {
    Div {
        DTerm { Text(label) }
        DDescription { Text(value) }
    }
}

@Composable
private fun StatBar(label: String, value: Double?, max: Double, key: String, showPercent: Boolean) {
    val pct = if (value != null && max > 0.0) (value / max * 100.0).coerceIn(0.0, 100.0) else 0.0
    val base = value?.toInt()?.toString() ?: "—"
    val percent = if (showPercent && value != null && max > 0.0) {
        (value / max * 100.0).roundToInt().toString() + "%"
    } else ""
    Div(attrs = { classes("stat-bar") }) {
        Span(attrs = { classes("stat-bar__label") }) {
            StatIcon(key)
            Text(" $label")
        }
        Span(attrs = { classes("stat-bar__track") }) {
            Span(attrs = {
                classes("stat-bar__fill")
                style { property("width", "${pct}%") }
            }) { }
        }
        Span(attrs = { classes("stat-bar__val") }) {
            Text(base)
            if (percent.isNotEmpty()) {
                Em { Text(percent) }
            }
        }
    }
}

/** Forms of one pedia slot, in pedia order, with tab labels and defaults. */
private data class SlotForms(
    val members: List<String>,
    val labels: Map<String, String>,
    val defaultMember: String?,
    val showTabs: Boolean
)

/**
 * Same-slot forms (Dreadmoth green/purple/red/yellow) that differ in skills,
 * element, stats or art. Returns null when the entry has no member data.
 */
private fun slotFormsFor(entry: CatalogEntry, detail: PediaDetail?, zh: Boolean): SlotForms? {
    if (detail == null) return null
    val memberSkills = detail.memberSkills
    if (memberSkills.isEmpty()) return null
    val langCode = I18n.lang.code
    // Follow the pedia's member order (base form first), then append any
    // skill-only members that are not listed in `members`.
    val members = (detail.members.filter { it in memberSkills } +
        memberSkills.keys.filter { it !in detail.members }.sorted())
        // Base form first, secret-skill variants last, whatever page we are on.
        .sortedBy { detail.memberEntries[it]?.secret == true }
    if (members.isEmpty()) return null
    // Tabs are needed when the forms differ at all, not only in their skills:
    // Dreadmoth colours share skill names but swap element/stats/art.
    val distinctForms = members.map { member ->
        val skillsMap = memberSkills[member] ?: emptyMap()
        val list = skillsMap[langCode] ?: skillsMap["en"] ?: skillsMap["zh"] ?: emptyList()
        val skillText = list.joinToString("|") { s ->
            listOf(
                s.slot, s.order.toString(), s.passive.toString(), s.secret.toString(),
                s.kind, s.type, s.name, s.desc, s.help, s.tu, s.tuText, s.useLimit
            ).joinToString("~")
        }
        val form = detail.memberEntries[member]
        listOf(
            skillText, form?.element, form?.statType, form?.artId,
            form?.rootStats?.toString(), form?.stars?.toString()
        ).joinToString("#")
    }.distinct().size
    val commonPrefix = members.reduceOrNull { acc, member ->
        acc.commonPrefixWith(member)
    } ?: ""
    val numericVariants = members.count { member ->
        member.removePrefix(commonPrefix).all { it.isDigit() }
    }
    val base = if (zh) detail.name else detail.nameEn.ifEmpty { detail.name }
    val labels = members.associateWith { member ->
        val form = detail.memberEntries[member]
        val hasSecretPeer = members.any { other ->
            other != member && detail.memberEntries[other]?.secret == true
        }
        val normalPeer = members.any { other ->
            other != member && detail.memberEntries[other]?.secret != true
        }
        val tag = when {
            form?.secret == true -> if (zh) "秘" else "Secret"
            // Base form of a secret-only pair needs no number suffix.
            hasSecretPeer && !normalPeer -> null
            else -> skillMemberTag(member, commonPrefix, numericVariants, zh)
        }
        if (tag == null) base else "$base · $tag"
    }
    val defaultMember = listOfNotNull(entry.id, entry.artId, detail.id, detail.artId)
        .firstOrNull { it in memberSkills }
        ?: members.first()
    return SlotForms(members, labels, defaultMember, members.size > 1 && distinctForms > 1)
}

@Composable
private fun SlotFormTabs(forms: SlotForms, activeMember: String?, onSelect: (String) -> Unit) {
    Div(attrs = {
        classes("skill-tabs")
        attr("role", "tablist")
        attr("aria-label", t("detail.slotForms"))
    }) {
        forms.members.forEach { member ->
            val on = member == activeMember
            Button(attrs = {
                classes(listOfNotNull("skill-tab", if (on) "on" else null))
                attr("type", "button")
                attr("role", "tab")
                attr("aria-selected", if (on) "true" else "false")
                attr("data-id", member)
                onClick { onSelect(member) }
            }) {
                Text(forms.labels[member] ?: member)
            }
        }
    }
}

@Composable
private fun SkillsBlock(
    detail: PediaDetail?,
    plus9: Boolean,
    awakened: Boolean,
    forms: SlotForms?,
    activeMember: String?,
    onSelectMember: (String) -> Unit
) {
    val langCode = I18n.lang.code
    val d = detail
    if (d == null) {
        P(attrs = { classes("muted") }) { Text("…") }
        return
    }

    val memberSkills = d.memberSkills
    if (forms != null && forms.showTabs) {
        SlotFormTabs(forms, activeMember, onSelectMember)
        val member = activeMember ?: forms.defaultMember
        val skillsMap = member?.let { memberSkills[it] } ?: emptyMap()
        val skills = skillsMap[langCode] ?: skillsMap["en"] ?: skillsMap["zh"] ?: emptyList()
        SkillList(skills, plus9, awakened)
    } else {
        val skills = if (memberSkills.isNotEmpty()) {
            val first = forms?.members?.firstOrNull() ?: memberSkills.keys.first()
            val skillsMap = memberSkills[first] ?: emptyMap()
            skillsMap[langCode] ?: skillsMap["en"] ?: skillsMap["zh"] ?: emptyList()
        } else {
            d.skills[langCode] ?: emptyList()
        }
        SkillList(skills, plus9, awakened)
    }
}

/** Short, readable suffix for a same-slot form tab (base / X / A / 紫 ...). */
private fun skillMemberTag(
    member: String,
    commonPrefix: String,
    numericVariants: Int,
    zh: Boolean
): String? {
    val suffix = member.removePrefix(commonPrefix)
    if (suffix.isEmpty()) return null
    if (suffix.all { it.isDigit() }) {
        if (numericVariants <= 1) return null
        return suffix.trimStart('0').ifEmpty { "0" }
    }
    val letters = suffix.takeWhile { it.isLetter() }
    val color = when (letters.lowercase()) {
        "green" -> if (zh) "绿" else "Green"
        "purple" -> if (zh) "紫" else "Purple"
        "red" -> if (zh) "红" else "Red"
        "yellow" -> if (zh) "黄" else "Yellow"
        "blue" -> if (zh) "蓝" else "Blue"
        "black" -> if (zh) "黑" else "Black"
        "white" -> if (zh) "白" else "White"
        else -> null
    }
    if (color != null) return color
    return letters.firstOrNull()?.uppercaseChar()?.toString() ?: suffix
}

@Composable
private fun SkillList(list: List<Skill>, plus9: Boolean, awakened: Boolean) {
    if (list.isEmpty()) {
        P(attrs = { classes("muted") }) { Text(t("detail.noSkill")) }
        return
    }
    list.forEach { s ->
        SkillItem(s, plus9, awakened)
    }
}

@Composable
private fun SkillItem(s: Skill, plus9: Boolean, awakened: Boolean) {
    val zh = I18n.lang == Lang.ZH
    val tag = when {
        s.passive -> t("detail.skillPassive")
        s.secret -> t("detail.skillSecret")
        else -> t("detail.skillActive")
    }
    val tagClass = if (s.secret) "skill-tag skill-tag--secret" else "skill-tag"
    val descHtml = s.desc?.let { enrichSkillMarkup(it, zh) } ?: ""
    val helpHtml = s.help?.let { enrichSkillMarkup(it, zh) } ?: ""
    val tu = s.tuText
        ?: if (s.tu != null && s.tu > 0) {
            if (plus9 || awakened) "${plus9Tu(s.tu)}TU"
            else "${s.tu}TU"
        } else null
    val limited = s.useLimit != null

    Div(attrs = {
        classes(
            listOfNotNull(
                "skill",
                if (s.passive) "passive" else null,
                if (s.secret) "secret" else null,
                if (limited) "limited" else null
            )
        )
    }) {
        Div(attrs = { classes("skill-head") }) {
            B {
                Text(s.name)
                if (tu != null) {
                    Span(attrs = { classes("skill-tu") }) { Text(tu) }
                }
                if (limited) {
                    val ul = s.useLimit
                    Span(attrs = {
                        classes("skill-limit")
                        attr("data-tip", t("detail.limitTip", "count" to ul.toString()))
                    }) {
                        Text(t("detail.limitBadge", "count" to ul.toString()))
                    }
                }
            }
            Span(attrs = { classes(tagClass.split(" ").filter { it.isNotEmpty() }) }) { Text(tag) }
        }
        if (descHtml.isNotEmpty()) {
            RichHtml(html = descHtml, classes = listOf("skill-desc"))
        }
        if (helpHtml.isNotEmpty()) {
            RichHtml(html = helpHtml, classes = listOf("skill-help"))
        }
    }
}

@Composable
private fun LoreAnalysisBlock(
    entry: CatalogEntry,
    detail: PediaDetail?,
    loreOpen: Boolean,
    analysisOpen: Boolean,
    onLoreOpen: () -> Unit,
    onAnalysisOpen: () -> Unit
) {
    val loreText = detail?.lore?.let { it[I18n.lang.code] ?: it["zh"] ?: it["en"] }
    val analysisMap = detail?.analysis ?: emptyMap()
    val analysisText = analysisMap[I18n.lang.code] ?: analysisMap["en"] ?: analysisMap["zh"]
    val showLore = detail != null && !loreText.isNullOrBlank()
    val showAnalysis = detail != null && !analysisText.isNullOrBlank()
    if (!showLore && !showAnalysis) return

    Div(attrs = { classes("lore-analysis-actions") }) {
        if (showLore) {
            Button(attrs = {
                classes("lore-analysis-btn", "lore-btn")
                attr("type", "button")
                onClick { onLoreOpen() }
            }) {
                Span(attrs = { classes("btn-label") }) { Text(t("detail.lore")) }
                Small { Text(t("detail.view")) }
            }
        }
        if (showAnalysis) {
            Button(attrs = {
                classes("lore-analysis-btn", "analysis-btn")
                attr("type", "button")
                onClick { onAnalysisOpen() }
            }) {
                Span(attrs = { classes("btn-label") }) { Text(t("detail.analysis")) }
                Small { Text(t("detail.view")) }
            }
        }
    }
}

@Composable
private fun EvoRow(line: List<CatalogEntry>, currentId: String) {
    val zh = I18n.lang == Lang.ZH
    Div(attrs = { classes("evo-row") }) {
        line.forEach { f ->
            val on = f.id == currentId
            A(attrs = {
                classes(listOfNotNull("evo-item", if (on) "on" else null))
                attr("href", "#/m/${f.id}")
            }) {
                MonsterIcon(f.id)
                B { Text("#${f.dex}") }
                Span { Text(f.displayName(zh)) }
                StarRow(starsGetInt(f.stars), starsGetInt(line.last().stars), cls = "star-row mini")
            }
        }
    }
}

@Composable
private fun FormsOverviewModal(
    line: List<CatalogEntry>,
    extraForms: List<CatalogEntry>,
    labels: Map<String, String>,
    currentId: String,
    onClose: () -> Unit
) {
    val zh = I18n.lang == Lang.ZH
    val forms = line + extraForms
    val maxStars = starsGetInt(forms.maxOfOrNull { it.stars } ?: 0.0)
    Overlay(classes = listOf("modal-overlay", "forms-overview-overlay"), onClose = onClose) {
        Div(attrs = {
            classes("modal-panel", "forms-overview-panel")
            attr("role", "dialog")
            attr("aria-modal", "true")
        }) {
            Button(attrs = {
                classes("modal-close")
                attr("type", "button")
                onClick { onClose() }
            }) { Text("×") }
            Div(attrs = { classes("section-heading") }) {
                Span { Text(t("detail.formsOverview")) }
                I { }
            }
            Div(attrs = { classes("forms-overview-track") }) {
                Div(attrs = { classes("forms-overview-row") }) {
                    forms.forEach { form ->
                        FormsOverviewCard(
                            form = form,
                            label = labels[form.id],
                            maxStars = maxStars,
                            zh = zh,
                            current = form.id == currentId
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun FormsOverviewCard(
    form: CatalogEntry,
    label: String?,
    maxStars: Int,
    zh: Boolean,
    current: Boolean
) {
    var loaded by remember(form.id) { mutableStateOf<LoadedMonster?>(null) }
    var canvasEl by remember(form.id) { mutableStateOf<HTMLCanvasElement?>(null) }

    LaunchedEffect(form.id) {
        loaded = if (form.hasArt) assets.get(form) else null
    }

    // Same idle loop as the detail portrait, one independent canvas per form.
    LaunchedEffect(loaded, canvasEl) {
        val m = loaded ?: return@LaunchedEffect
        val canvas = canvasEl ?: return@LaunchedEffect
        val clip = m.idle
        val ctx = canvas.getContext("2d") as CanvasRenderingContext2D
        val start = window.performance.now()
        while (true) {
            val elapsed = (window.performance.now() - start) / 1000.0
            val time = if (clip != null && clip.duration > 0.0) elapsed % clip.duration else 0.0
            drawMonster(ctx, m, poseAt(m, time, clip), m.bounds, canvas.width.toDouble(), canvas.height.toDouble())
            delay(16.milliseconds)
        }
    }

    Div(attrs = {
        classes(listOfNotNull("forms-overview-card", if (current) "on" else null))
    }) {
        Div(attrs = { classes("forms-overview-art") }) {
            if (form.hasArt) {
                Canvas(attrs = {
                    attr("width", PORTRAIT_CANVAS_SIZE.toString())
                    attr("height", PORTRAIT_CANVAS_SIZE.toString())
                    attr("role", "img")
                    attr("aria-label", form.displayName(zh))
                }) {
                    DisposableEffect(form.id) {
                        canvasEl = scopeElement
                        onDispose { canvasEl = null }
                    }
                }
            } else {
                Div(attrs = { classes("forms-overview-noart") }) {
                    MonsterIcon(form.id)
                    HtmlSpan(t("art.offline"))
                }
            }
        }
        Div(attrs = { classes("forms-overview-meta") }) {
            StarRow(starsGetInt(form.stars), maxStars, cls = "star-row overview")
            Div(attrs = { classes("forms-overview-name") }) {
                Text(label ?: form.displayName(zh))
            }
        }
    }
}

@Composable
private fun DetailTextModal(title: String, bodyHtml: String, onClose: () -> Unit) {
    Overlay(classes = listOf("modal-overlay"), onClose = onClose) {
        Div(attrs = {
            classes("modal-panel")
            attr("role", "dialog")
            attr("aria-modal", "true")
        }) {
            Button(attrs = {
                classes("modal-close")
                attr("type", "button")
                onClick { onClose() }
            }) { Text("×") }
            Div(attrs = { classes("section-heading") }) {
                Span { Text(title) }
                I { }
            }
            Div(attrs = { classes("modal-body") }) {
                RawHtml(bodyHtml)
            }
        }
    }
}
