package com.neomonsters.i18n

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.browser.localStorage
import kotlinx.browser.window

enum class Lang(val code: String, val label: String) {
    ZH("zh", "中文"),
    EN("en", "English");

    companion object {
        fun from(code: String?): Lang = entries.firstOrNull { it.code == code } ?: ZH
    }
}

object I18n {
    private const val STORAGE_KEY = "nm.lang"

    private fun detectBrowserLang(): Lang {
        val navLang = runCatching {
            val langs = window.navigator.asDynamic().languages as? Array<String>
            val primary = langs?.firstOrNull()
            primary ?: window.navigator.language
        }.getOrNull()
        val code = navLang?.lowercase() ?: return Lang.EN
        return if (code.startsWith("en")) Lang.EN else Lang.ZH
    }

    private fun initialLang(): Lang {
        val stored = runCatching { localStorage.getItem(STORAGE_KEY) }.getOrNull()
            ?.takeIf { it.isNotBlank() }
            ?.let { Lang.from(it) }
        return stored ?: detectBrowserLang()
    }

    /**
     * Compose state: any composable that resolves a string via [get]/[t] during
     * composition reads this, so switching the language recomposes the tree.
     */
    var lang: Lang by mutableStateOf(initialLang())
        private set

    fun setLang(next: Lang) {
        lang = next
        runCatching { localStorage.setItem(STORAGE_KEY, next.code) }
        window.dispatchEvent(org.w3c.dom.events.Event("nm-lang-changed"))
    }

    private val en: Map<String, String> = mapOf(
        "app.title" to "NEO MONSTERS",
        "app.subtitle" to "RESOURCE ARCHIVE",
        "stat.records" to "RECORDS",
        "stat.artLocal" to "ART LOCAL",
        "hero.eyebrow" to "DATABASE",
        "hero.title1" to "MONSTER",
        "hero.title2" to "ENCYCLOPEDIA",
        "hero.lede" to "Let's take a look at the monsters",
        "hero.sealTop" to "FIELD",
        "hero.sealBottom" to "RECORDS<br/>INDEXED",
        "search.placeholder" to "Search name or ID...",
        "count.species" to "SPECIES",
        "section.records" to "CREATURE RECORDS",
        "section.selectHint" to "SELECT TO INSPECT",
        "empty.title" to "NO RECORDS FOUND",
        "empty.body" to "Adjust the filters to return to the field index.",
        "empty.reset" to "RESET FILTERS",
        "footer.left" to "NEO MONSTERS RESOURCE ARCHIVE",
        "detail.back" to "BACK TO INDEX",
        "detail.record" to "RECORD",
        "detail.parts" to "PARTS",
        "detail.recordId" to "RECORD ID",
        "detail.playAttack" to "PLAY ATTACK",
        "detail.notFound" to "Record not found.",
        "detail.unreleased" to "Unreleased monster — info may change at any time, for reference only.",
        "detail.evolution" to "EVOLUTION LINE",
        "detail.formsOverview" to "FORM OVERVIEW",
        "detail.lore" to "MONSTER STORY",
        "detail.analysis" to "ANALYSIS",
        "detail.skills" to "SKILLS",
        "detail.baseStats" to "BASE STATS",
        "detail.statType" to "STAT TYPE",
        "detail.slotForms" to "SLOT FORMS",
        "detail.artFrom" to "ART FROM",
        "detail.noSkill" to "No skill data.",
        "detail.skillPassive" to "PASSIVE",
        "detail.skillSecret" to "SECRET",
        "detail.skillActive" to "ACTIVE",
        "detail.limitBadge" to "{count}×",
        "detail.limitTip" to "Limited to {count} uses per battle",
        "detail.view" to "VIEW",
        "detail.cost" to "cost {value}",
        "detail.plus9" to "+9 BONUS",
        "art.offline" to "ART<br/>OFFLINE",
        "page.prev" to "PREV",
        "page.next" to "NEXT",
        "page.of" to "OF",
        "page.perPage" to "PER PAGE",
        "filter.all" to "ALL",
        "faction.none" to "No Faction",
        "sort.dex" to "DEX",
        "sort.cost" to "COST",
        "sort.rarity" to "RARITY",
        "sort.name" to "NAME",
        "toolbar.tribe" to "TRIBE",
        "toolbar.faction" to "FACTION",
        "toolbar.rarity" to "RARITY",
        "toolbar.sort" to "SORT",
        "toolbar.element" to "ELEMENT"
    )

    private val zh: Map<String, String> = mapOf(
        "app.title" to "梦幻怪兽",
        "app.subtitle" to "资源档案",
        "stat.records" to "收录",
        "stat.artLocal" to "本地素材",
        "hero.eyebrow" to "数据库",
        "hero.title1" to "怪兽",
        "hero.title2" to "图鉴",
        "hero.lede" to "来看看怪兽们吧！",
        "hero.sealTop" to "图鉴",
        "hero.sealBottom" to "已收录<br/>条目",
        "search.placeholder" to "搜索名称或编号…",
        "count.species" to "个种族",
        "section.records" to "怪兽档案",
        "section.selectHint" to "点击查看详情",
        "empty.title" to "没有匹配的记录",
        "empty.body" to "调整筛选条件以返回图鉴列表。",
        "empty.reset" to "重置筛选",
        "footer.left" to "梦幻怪兽资源档案",
        "detail.back" to "返回图鉴",
        "detail.record" to "档案",
        "detail.parts" to "个部件",
        "detail.recordId" to "档案编号",
        "detail.playAttack" to "播放攻击",
        "detail.notFound" to "未找到该档案。",
        "detail.unreleased" to "未实装怪兽信息可能随时变更，仅供参考",
        "detail.evolution" to "进化链",
        "detail.formsOverview" to "形态总览",
        "detail.lore" to "怪兽故事",
        "detail.analysis" to "怪兽分析",
        "detail.skills" to "技能",
        "detail.baseStats" to "基础属性",
        "detail.statType" to "成长类型",
        "detail.slotForms" to "同槽形态",
        "detail.artFrom" to "素材来源",
        "detail.noSkill" to "没有技能数据。",
        "detail.skillPassive" to "被动",
        "detail.skillSecret" to "秘密",
        "detail.skillActive" to "主动",
        "detail.limitBadge" to "限{count}次",
        "detail.limitTip" to "每场战斗限用{count}次",
        "detail.view" to "点击查看",
        "detail.cost" to "cost {value}",
        "detail.plus9" to "+9加成",
        "art.offline" to "素材<br/>未下载",
        "page.prev" to "上一页",
        "page.next" to "下一页",
        "page.of" to "/",
        "page.perPage" to "每页",
        "filter.all" to "全部",
        "faction.none" to "无阵营",
        "sort.dex" to "图鉴编号",
        "sort.cost" to "COST",
        "sort.rarity" to "稀有度",
        "sort.name" to "名称",
        "toolbar.tribe" to "种族",
        "toolbar.faction" to "阵营",
        "toolbar.rarity" to "稀有度",
        "toolbar.sort" to "排序",
        "toolbar.element" to "属性"
    )

    operator fun get(key: String): String =
        (if (lang == Lang.ZH) zh[key] ?: en[key] else en[key]) ?: key

    fun get(key: String, vararg params: Pair<String, Any?>): String {
        var raw = get(key)
        for ((k, v) in params) {
            raw = raw.replace("{$k}", v?.toString() ?: "")
        }
        return raw
    }
}

fun t(key: String): String = I18n[key]
fun t(key: String, vararg params: Pair<String, Any?>): String = I18n.get(key, *params)
