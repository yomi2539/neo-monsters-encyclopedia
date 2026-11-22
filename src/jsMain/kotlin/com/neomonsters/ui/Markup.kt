package com.neomonsters.ui

import kotlin.math.roundToInt

/**
 * The game's skill text uses NGUI-style inline colour markup: `[RRGGBB]` opens a
 * colour and `[-]` closes it. Convert to HTML, escaping everything else so the
 * data tables can never inject markup of their own.
 */
private val COLOR = Regex("^[0-9A-Fa-f]{6}$")

fun escapeHtml(s: String): String = buildString(s.length) {
    for (c in s) when (c) {
        '&' -> append("&amp;")
        '<' -> append("&lt;")
        '>' -> append("&gt;")
        '"' -> append("&quot;")
        '\'' -> append("&#39;")
        else -> append(c)
    }
}

fun gameMarkupToHtml(text: String?, light: Boolean = AppTheme.isLight): String {
    if (text.isNullOrEmpty()) return ""
    val out = StringBuilder()
    var open = 0
    var i = 0
    while (i < text.length) {
        val lb = text.indexOf('[', i)
        if (lb < 0) {
            out.append(escapeHtml(text.substring(i)))
            break
        }
        val rb = text.indexOf(']', lb + 1)
        if (rb < 0) {
            out.append(escapeHtml(text.substring(i)))
            break
        }
        out.append(escapeHtml(text.substring(i, lb)))
        val tag = text.substring(lb + 1, rb)
        when {
            tag == "-" -> {
                if (open > 0) {
                    out.append("</span>")
                    open--
                }
            }
            COLOR.matches(tag) -> {
                // Game colors are tuned for the dark theme; darken them for
                // the light theme so they stay readable on white.
                val c = if (light) darkenForLight(tag) else tag
                out.append("<span style=\"color:#").append(c).append("\">")
                open++
            }
            // Anything else is literal text, not markup we understand.
            else -> out.append(escapeHtml(text.substring(lb, rb + 1)))
        }
        i = rb + 1
    }
    repeat(open) { out.append("</span>") }
    return out.toString()
}

/**
 * Scales each channel so a game color (tuned for dark backgrounds) keeps its
 * hue but gains contrast on light backgrounds. E.g. FFFF00 -> 8C8C00.
 */
fun darkenForLight(hex: String): String {
    fun adj(v: Int): String =
        v.let { (it * 0.55).roundToInt().coerceIn(0, 255) }.toString(16).padStart(2, '0').uppercase()
    val r = hex.substring(0, 2).toInt(16)
    val g = hex.substring(2, 4).toInt(16)
    val b = hex.substring(4, 6).toInt(16)
    return adj(r) + adj(g) + adj(b)
}

/** Buff/debuff that can appear as coloured text inside a skill description. */
data class BuffDef(
    val key: String,
    val zhTerms: List<String>,
    val enTerms: List<String>,
    val icon: String,
    val zhLabel: String,
    val enLabel: String,
    val zhDesc: String,
    val enDesc: String
)

object Buffs {
    val all: List<BuffDef> = listOf(
        BuffDef(
            key = "poison", zhTerms = listOf("中毒状态"), enTerms = listOf("poisoned", "poisoning"),
            icon = "poison.png", zhLabel = "中毒", enLabel = "Poison",
            zhDesc = "每回合受到伤害，可叠加，持续至被净化。",
            enDesc = "Takes damage over time each turn until cleansed."
        ),
        BuffDef(
            key = "sleep", zhTerms = listOf("睡眠状态"), enTerms = listOf("sleeping", "asleep"),
            icon = "sleep.png", zhLabel = "睡眠", enLabel = "Sleep",
            zhDesc = "无法行动，受到伤害时苏醒，最长持续300秒。",
            enDesc = "Cannot act; wakes on damage. Up to 300s."
        ),
        BuffDef(
            key = "stun", zhTerms = listOf("眩晕状态"), enTerms = listOf("stunned"),
            icon = "stun.png", zhLabel = "眩晕", enLabel = "Stun",
            zhDesc = "无法行动，免疫眩晕的怪兽不受影响。",
            enDesc = "Cannot act; blocked by Stun immunity/protection."
        ),
        BuffDef(
            key = "shield", zhTerms = listOf("护盾状态"), enTerms = listOf("shielded"),
            icon = "shield.png", zhLabel = "护盾", enLabel = "Shield",
            zhDesc = "抵挡下一次受到的伤害，命中后移除。",
            enDesc = "Blocks the next incoming damage, then removed."
        ),
        BuffDef(
            key = "stealth", zhTerms = listOf("匿踪状态"), enTerms = listOf("stealthed"),
            icon = "stealth.png", zhLabel = "匿踪", enLabel = "Stealth",
            zhDesc = "免疫除单体外的多目标攻击，受到伤害后移除。",
            enDesc = "Immune to multi-target damage until hit."
        ),
        BuffDef(
            key = "death", zhTerms = listOf("死亡宣判"), enTerms = listOf("death sentence", "death sentenced"),
            icon = "death.png", zhLabel = "死亡宣判", enLabel = "Death Sentence",
            zhDesc = "倒计时结束后直接死亡，可被驱散。",
            enDesc = "Dies when counter expires; can be cleansed."
        ),
        BuffDef(
            key = "marked", zhTerms = listOf("标记状态"), enTerms = listOf("marked"),
            icon = "marked.png", zhLabel = "标记", enLabel = "Marked",
            zhDesc = "受到伤害时移除，标记目标易受额外伤害。",
            enDesc = "Removed on damage; takes extra damage while marked."
        ),
        BuffDef(
            key = "rose", zhTerms = listOf("玫瑰", "蔷薇"), enTerms = listOf("rose"),
            icon = "rose.png", zhLabel = "玫瑰", enLabel = "Rose",
            zhDesc = "特殊倒计时效果，触发后产生强力治愈或转化。",
            enDesc = "Countdown that triggers a powerful heal/transform."
        ),
        BuffDef(
            key = "mushroom", zhTerms = listOf("香菇状态", "香菇"), enTerms = listOf("Mushroom"),
            icon = "MushroomIcon.png", zhLabel = "香菇", enLabel = "Mushroom",
            zhDesc = "特殊状态，携带者成为特定技能（如胞子突刺、蓝瘦香菇）的目标，触发爆击等额外效果，可被净化移除。",
            enDesc = "Special buff, holder becomes target for specific skills such as Spored Pierce, can be removed by Purify and triggers extra damage."
        )
    )

    private val zhSorted: List<Pair<String, BuffDef>> = all.flatMap { b -> b.zhTerms.map { it to b } }.sortedByDescending { it.first.length }
    private val enSorted: List<Pair<String, BuffDef>> = all.flatMap { b -> b.enTerms.map { it to b } }.sortedByDescending { it.first.length }

    fun sorted(zh: Boolean): List<Pair<String, BuffDef>> = if (zh) zhSorted else enSorted
}

object CommonSkills {
    val all: List<BuffDef> = listOf(
        BuffDef(
            key = "holdGround", zhTerms = listOf("超凡意志"), enTerms = listOf("Hold Ground"),
            icon = "HoldGroundIcon.png", zhLabel = "超凡意志", enLabel = "Hold Ground",
            zhDesc = "若此怪兽的生命值多于1且即将阵亡时，会以1点HP幸存。此效果不适用于具有穿刺伤害或即死效果的技能。",
            enDesc = "If this monster would die with more than 1 HP, it survives with 1 HP instead. Does not work against Piercing or Instant Death skills."
        ),
        BuffDef(
            key = "divineShield", zhTerms = listOf("神盾"), enTerms = listOf("Shield"),
            icon = "ShieldIcon.png", zhLabel = "神盾", enLabel = "Shield",
            zhDesc = "产生一个护盾来阻挡下一次可能造成的伤害。",
            enDesc = "Applies a Shield to user."
        ),
        BuffDef(
            key = "stunImmunity", zhTerms = listOf("眩晕免疫"), enTerms = listOf("Stun Immunity"),
            icon = "StunImmunityIcon.png", zhLabel = "眩晕免疫", enLabel = "Stun Immunity",
            zhDesc = "这只怪兽不会被眩晕。",
            enDesc = "Immune to stun."
        ),
        BuffDef(
            key = "poisonImmunity", zhTerms = listOf("毒素免疫"), enTerms = listOf("Poison Immunity"),
            icon = "PoisonImmunityIcon.png", zhLabel = "毒素免疫", enLabel = "Poison Immunity",
            zhDesc = "这只怪兽免疫中毒。",
            enDesc = "Immune to poison."
        ),
        BuffDef(
            key = "sleepImmunity", zhTerms = listOf("睡眠免疫"), enTerms = listOf("Sleep Immunity"),
            icon = "SleepImmunityIcon.png", zhLabel = "睡眠免疫", enLabel = "Sleep Immunity",
            zhDesc = "此怪兽对睡眠效果免疫。",
            enDesc = "Immune to sleep."
        ),
        BuffDef(
            key = "camouflage", zhTerms = listOf("虚幻之躯"), enTerms = listOf("Camouflage"),
            icon = "StealthIcon.png", zhLabel = "虚幻之躯", enLabel = "Camouflage",
            zhDesc = "这只怪兽无视敌方怪兽所有两个或多个目标的攻击和主动技能，除非场上只有它自己。",
            enDesc = "Has permanent stealth."
        ),
        BuffDef(
            key = "purify", zhTerms = listOf("净化"), enTerms = listOf("Purify"),
            icon = "StarIcon.png", zhLabel = "净化", enLabel = "Purify",
            zhDesc = "这个技能移除所有队友的中毒和睡眠效果。",
            enDesc = "Removes Poison and Sleep from all teammates."
        ),
        BuffDef(
            key = "overwatch", zhTerms = listOf("电光石火"), enTerms = listOf("Overwatch"),
            icon = "OverwatchIcon.png", zhLabel = "电光石火", enLabel = "Overwatch",
            zhDesc = "这个技能影响使用者。下次受到攻击时，其等待行动时间归零。若使用者处于中毒或睡眠状态时则无效。",
            enDesc = "Applies Overwatch to user; when the user is next hit, seconds reset to 0. Unusable if user is poisoned."
        )
    )

    private val zhSorted: List<Pair<String, BuffDef>> = all.flatMap { b -> b.zhTerms.map { it to b } }.sortedByDescending { it.first.length }
    private val enSorted: List<Pair<String, BuffDef>> = all.flatMap { b -> b.enTerms.map { it to b } }.sortedByDescending { it.first.length }

    fun sorted(zh: Boolean): List<Pair<String, BuffDef>> = if (zh) zhSorted else enSorted
}

object MonsterIndex {
    var zhMap: Map<String, String> = emptyMap()
    var enMap: Map<String, String> = emptyMap()
    var zhEntries: List<Pair<String, String>> = emptyList()
    var enEntries: List<Pair<String, String>> = emptyList()

    fun build(catalog: List<com.neomonsters.data.CatalogEntry>) {
        val zh = linkedMapOf<String, String>()
        val en = linkedMapOf<String, String>()
        val sorted = catalog.sortedBy { it.dex }
        for ((id, _, name, nameEn) in sorted) {
            val zhName = name.trim()
            val enName = nameEn.trim().ifEmpty { name.trim() }
            if (zhName.isNotEmpty()) zh[zhName] = id
            if (enName.isNotEmpty()) en[enName] = id
            if (enName.isNotEmpty() && !enName.endsWith("s")) {
                val plural = enName + "s"
                en[plural] = id
            }
        }
        zhMap = zh
        enMap = en
        zhEntries = zh.entries.map { it.key to it.value }.sortedByDescending { it.first.length }
        enEntries = en.entries.map { it.key to it.value }.sortedByDescending { it.first.length }
    }

    fun entries(zh: Boolean): List<Pair<String, String>> = if (zh) zhEntries else enEntries
}

fun enrichSkillMarkup(text: String?, zh: Boolean, light: Boolean = AppTheme.isLight): String {
    val base = gameMarkupToHtml(text, light)
    if (base.isEmpty()) return base
    var html = linkMonsters(base, zh)
    html = injectCommonSkills(html, zh)
    html = injectBuffs(html, zh)
    return html
}

private fun replaceOutsideTags(html: String, pattern: Regex, replacer: (MatchResult) -> String): String {
    val tagRe = Regex("<[^>]*>")
    var last = 0
    val out = StringBuilder(html.length + 256)
    val stack = mutableListOf<Boolean>()
    fun insideProtected(): Boolean = stack.any { it }
    for (m in tagRe.findAll(html)) {
        val text = html.substring(last, m.range.first)
        if (text.isNotEmpty()) {
            if (insideProtected()) out.append(text)
            else out.append(pattern.replace(text, replacer))
        }
        val tag = m.value
        out.append(tag)
        when {
            tag.startsWith("<span") -> {
                val isProtected = tag.contains("buff-inline") || tag.contains("buff-tip")
                stack.add(isProtected)
            }
            tag.startsWith("<a") -> {
                val isProtected = tag.contains("monster-link") || tag.contains("buff-inline")
                stack.add(isProtected)
            }
            tag == "</span>" || tag == "</a>" -> {
                if (stack.isNotEmpty()) stack.removeAt(stack.lastIndex)
            }
            else -> Unit
        }
        last = m.range.last + 1
    }
    if (last < html.length) {
        val tail = html.substring(last)
        if (insideProtected()) out.append(tail)
        else out.append(pattern.replace(tail, replacer))
    }
    return out.toString()
}

private fun linkMonsters(html: String, zh: Boolean): String {
    val entries = MonsterIndex.entries(zh)
    if (entries.isEmpty()) return html
    val idByName = if (zh) MonsterIndex.zhMap else MonsterIndex.enMap
    val terms = entries.map { it.first }
    val escaped = terms.map { Regex.escape(it) }
    val pattern = if (zh) Regex(escaped.joinToString("|"))
    else Regex("(?<![A-Za-z0-9_])(${escaped.joinToString("|")})(?![A-Za-z0-9_])", RegexOption.IGNORE_CASE)
    val lookup = if (zh) idByName else idByName.mapKeys { it.key.lowercase() }
    return replaceOutsideTags(html, pattern) { mr ->
        val matched = mr.value
        val key = if (zh) matched else matched.lowercase()
        val id = lookup[key] ?: return@replaceOutsideTags matched
        "<a href=\"#/m/${escapeHtml(id)}\" class=\"monster-link\">${escapeHtml(matched)}</a>"
    }
}

private fun injectBuffs(html: String, zh: Boolean): String {
    val sorted = Buffs.sorted(zh)
    if (sorted.isEmpty()) return html
    val termToDef = mutableMapOf<String, BuffDef>()
    for ((term, def) in sorted) {
        val k = if (zh) term else term.lowercase()
        if (k !in termToDef) termToDef[k] = def
    }
    val escaped = sorted.map { Regex.escape(it.first) }
    val pattern = if (zh) Regex(escaped.joinToString("|"))
    else Regex("(?<![A-Za-z0-9_])(${escaped.joinToString("|")})(?![A-Za-z0-9_])", RegexOption.IGNORE_CASE)
    return replaceOutsideTags(html, pattern) { mr ->
        val matched = mr.value
        val key = if (zh) matched else matched.lowercase()
        val def = termToDef[key] ?: return@replaceOutsideTags matched
        val label = if (zh) def.zhLabel else def.enLabel
        val desc = if (zh) def.zhDesc else def.enDesc
        "<span class=\"buff-inline\" data-buff=\"${def.key}\" tabindex=\"0\"><img class=\"buff-icon\" src=\"assets/buffs/${def.icon}\" alt=\"\" loading=\"lazy\"/><span class=\"buff-term\">${escapeHtml(matched)}</span><span class=\"buff-tip\" role=\"tooltip\"><b>${escapeHtml(label)}</b><span>${escapeHtml(desc)}</span></span></span>"
    }
}

private fun injectCommonSkills(html: String, zh: Boolean): String {
    val sorted = CommonSkills.sorted(zh)
    if (sorted.isEmpty()) return html
    val termToDef = mutableMapOf<String, BuffDef>()
    for ((term, def) in sorted) {
        val k = if (zh) term else term.lowercase()
        if (k !in termToDef) termToDef[k] = def
    }
    val escaped = sorted.map { Regex.escape(it.first) }
    val pattern = if (zh) Regex(escaped.joinToString("|"))
    else Regex("(?<![A-Za-z0-9_])(${escaped.joinToString("|")})(?![A-Za-z0-9_])", RegexOption.IGNORE_CASE)
    return replaceOutsideTags(html, pattern) { mr ->
        val matched = mr.value
        val key = if (zh) matched else matched.lowercase()
        val def = termToDef[key] ?: return@replaceOutsideTags matched
        val label = if (zh) def.zhLabel else def.enLabel
        val desc = if (zh) def.zhDesc else def.enDesc
        "<span class=\"buff-inline\" data-buff=\"${def.key}\" tabindex=\"0\"><img class=\"buff-icon\" src=\"assets/buffs/${def.icon}\" alt=\"\" loading=\"lazy\"/><span class=\"buff-term\">${escapeHtml(matched)}</span><span class=\"buff-tip\" role=\"tooltip\"><b>${escapeHtml(label)}</b><span>${escapeHtml(desc)}</span></span></span>"
    }
}

/** Element/tribe ids are internal English; give them a localized label. */
object Terms {
        private val elementZh = mapOf(
        "Fire" to "烈焰", "Water" to "水流", "Earth" to "大地", "Air" to "风暴",
        "Life" to "神圣", "Death" to "暗影", "Aether" to "以太", "Arcane" to "以太"
    )
        private val tribeZh = mapOf(
        "Beast" to "兽族", "Dragon" to "龙族", "Humanoid" to "类人族", "Aquatic" to "水生族",
        "Robotic" to "机械族", "Phantom" to "鬼魂族", "Rock" to "岩石族", "Reptile" to "爬虫族",
        "Plant" to "植物族", "Demon" to "恶魔族", "Bug" to "虫族", "Bird" to "鸟族",
        "Angelic" to "神圣族", "Exotic" to "异域"
    )
    private val statZh = mapOf(
        "Balanced" to "均衡", "Attack" to "攻击", "MaxAttack" to "极攻",
        "Defense" to "防御", "MaxDefense" to "极防",
        "MaxAttackPlus" to "极攻+", "MaxDefensePlus" to "极防+"
    )
    private val statNameZh = mapOf("Speed" to "速度", "HP" to "生命", "Attack" to "攻击", "Defense" to "防御")

    fun element(id: String?, zh: Boolean): String =
        id?.let { if (zh) elementZh[it] ?: it else it } ?: "—"

    fun tribe(id: String?, zh: Boolean): String =
        id?.let { if (zh) tribeZh[it] ?: it else it } ?: "—"

    fun statType(id: String?, zh: Boolean): String =
        id?.let { if (zh) statZh[it] ?: it else it } ?: "—"

    fun statName(id: String, zh: Boolean): String = if (zh) statNameZh[id] ?: id else id

    fun faction(id: String?, zh: Boolean, factions: List<com.neomonsters.data.FactionInfo> = emptyList()): String {
        if (id == null) return if (zh) "无" else "None"
        val found = factions.firstOrNull { it.id == id }
        return found?.displayName(zh) ?: if (zh) id else id
    }

    fun factionClass(id: String?): String = "fa-" + (id?.lowercase()?.replace(Regex("[^a-z0-9]"), "-") ?: "none")

    /** Stable CSS class so elements get consistent accent colours. */
    fun elementClass(id: String?): String = "el-" + (id?.lowercase() ?: "none")

    /** Stable CSS class so tribes get consistent accent colours. */
    fun tribeClass(id: String?): String = "tr-" + (id?.lowercase() ?: "none")

    val elements = listOf("Fire", "Water", "Earth", "Air", "Life", "Death")
    val tribes = listOf(
        "Beast", "Dragon", "Humanoid", "Aquatic", "Robotic", "Phantom", "Rock",
        "Reptile", "Plant", "Demon", "Bug", "Bird", "Angelic"
    )
}
