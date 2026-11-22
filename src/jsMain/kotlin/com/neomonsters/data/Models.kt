package com.neomonsters.data

import kotlinx.serialization.Serializable

/**
 * One pedia slot, keyed by the game's own dex `index`. Stage entries that share
 * a dex index (a hidden form plus its canonical form) collapse into one of
 * these; `members` lists the raw stage names behind it and `artId` names the
 * stage whose sheet is actually rendered.
 */
@Serializable
data class CatalogEntry(
    val id: String,
    val dex: Int = 0,
    val name: String,
    val nameEn: String = "",
    val element: String? = null,
    val tribe: String? = null,
    val cost: Int? = null,
    val stars: Double = 0.0,
    val group: String? = null,
    val faction: String? = null,
    val artId: String? = null,
    val members: List<String> = emptyList(),
    val parts: Int = 0,
    val ppp: Double = 1.0,
    val sheet: String? = null,
    val atlas: String? = null,
    val rig: String? = null,
    val idle: String? = null,
    val attack: String? = null,
    val shard: Int = 0,
    /** Style variant (时装怪兽): Monsters.xml StyleCubeForm, exchanged with Style Cubes. */
    val style: Boolean = false,
    /**
     * Secret-skill variant (e.g. Fishsoldierking04): same monster, extra secret
     * skill and different element. Kept out of the evolution chain and shown as
     * a skill form of [variantOf] instead.
     */
    val variantOf: String? = null
) {
    /** Art for these monsters was never downloaded by the game client. */
    val hasArt: Boolean get() = sheet != null && atlas != null && rig != null

    fun displayName(zh: Boolean): String = if (zh) name else nameEn.ifEmpty { name }
}

@Serializable
data class FactionInfo(
    val id: String,
    val labelKey: String = "",
    val name: String = "",
    val nameEn: String = ""
) {
    fun displayName(zh: Boolean): String = if (zh) name else nameEn.ifEmpty { name }
}

@Serializable
data class Catalog(
    val generated: String,
    val entries: List<CatalogEntry>,
    /** Catalog-wide maximum per base stat, used to scale the stat bars. */
    val statMax: Map<String, Double> = emptyMap(),
    val factions: List<FactionInfo> = emptyList()
)

@Serializable
data class Skill(
    val slot: String,
    val order: Int = 0,
    val passive: Boolean = false,
    /** Secret Skill: locked 5th move, once per battle, unlocked with materials. */
    val secret: Boolean = false,
    val kind: String = "",
    val type: String = "",
    val name: String,
    val desc: String? = null,
    val help: String? = null,
    /** TU cost of an active skill; null for passives and instant (<=0) moves. */
    val tu: Int? = null,
    /** Game-provided display text instead of the number ("Sacrifice Self", "-"). */
    val tuText: String? = null,
    /** Limited-use active skills: how many times it can be used per battle. */
    val useLimit: Int? = null
)

/**
 * One same-slot form of a pedia entry (e.g. Dreadmoth green / purple / red /
 * yellow). These forms share a dex slot but can differ in element, stats, art
 * and skills, so the detail page switches the whole context when its tab is
 * selected.
 */
@Serializable
data class MemberEntry(
    val id: String,
    val name: String = "",
    val nameEn: String = "",
    val element: String? = null,
    val tribe: String? = null,
    val cost: Int? = null,
    val stars: Double = 0.0,
    val statType: String? = null,
    val rootStats: Map<String, Double> = emptyMap(),
    val artId: String? = null,
    val sheet: String? = null,
    val rig: String? = null,
    val atlas: String? = null,
    val idle: String? = null,
    val attack: String? = null,
    val shard: Int = 0,
    val ppp: Double = 1.0,
    val parts: Int = 0,
    val style: Boolean = false,
    /** This form exists only after its secret skill (元素转换) is unlocked. */
    val secret: Boolean = false
) {
    val hasArt: Boolean get() = sheet != null && atlas != null && rig != null

    fun displayName(zh: Boolean): String = if (zh) name else nameEn.ifEmpty { name }

    fun toCatalogEntry(): CatalogEntry = CatalogEntry(
        id = id,
        name = name,
        nameEn = nameEn,
        element = element,
        tribe = tribe,
        cost = cost,
        stars = stars,
        artId = artId,
        sheet = sheet,
        rig = rig,
        atlas = atlas,
        idle = idle,
        attack = attack,
        shard = shard,
        ppp = ppp,
        parts = parts,
        style = style
    )
}

@Serializable
data class PediaDetail(
    val id: String,
    val dex: Int = 0,
    val name: String,
    val nameEn: String = "",
    val element: String? = null,
    val tribe: String? = null,
    val cost: Int? = null,
    val stars: Double = 0.0,
    val group: String? = null,
    val faction: String? = null,
    val artId: String? = null,
    val members: List<String> = emptyList(),
    val statType: String? = null,
    val rootStats: Map<String, Double> = emptyMap(),
    val evolveTo: String? = null,
    val devolveTo: String? = null,
    val skills: Map<String, List<Skill>> = emptyMap(),
    val memberSkills: Map<String, Map<String, List<Skill>>> = emptyMap(),
    /** Per same-slot form metadata, including art when that form has its own. */
    val memberEntries: Map<String, MemberEntry> = emptyMap(),
    val lore: Map<String, String> = emptyMap(),
    val analysis: Map<String, String> = emptyMap(),
    val style: Boolean = false
)

@Serializable
data class CanvasSize(val w: Int = 0, val h: Int = 0)

/**
 * One rig node = one Unity Transform. Values are LOCAL, exactly as serialized in
 * the prefab, so an AnimationClip can override any node's TRS before the
 * hierarchy is composed (which is what the game does).
 *
 * `parent` is an index into the node list (-1 for the root); nodes are in
 * pre-order so a parent always precedes its children.
 * `path` is the clip-curve path, relative to the node owning the Animation
 * component, or null for nodes outside that subtree.
 * `order` is SpriteRenderer.m_SortingOrder — the real paint order.
 * `align` is the resolved normalized pivot (y from the BOTTOM edge).
 */
@Serializable
data class RigNode(
    val i: Int,
    val name: String,
    val parent: Int,
    val sib: Int,
    val path: String? = null,
    val x: Double,
    val y: Double,
    val ang: Double,
    val sx: Double,
    val sy: Double,
    val order: Int? = null,
    val frame: String? = null,
    val pivot: Int? = null,
    val align: List<Double>? = null
)

/** `ppp` = Character.pixelsPerPoint; a sprite's quad is frame_px / ppp units. */
@Serializable
data class Rig(
    val name: String,
    val animBase: Int = -1,
    val ppp: Double = 1.0,
    val canvas: CanvasSize? = null,
    val nodes: List<RigNode>
)

@Serializable
data class AtlasRect(val x: Int = 0, val y: Int = 0, val w: Int = 0, val h: Int = 0)

@Serializable
data class AtlasSize(val w: Int = 0, val h: Int = 0)

@Serializable
data class AtlasFrame(
    val frame: AtlasRect,
    val rotated: Boolean = false,
    val trimmed: Boolean = false,
    val spriteSourceSize: AtlasRect = AtlasRect(),
    val sourceSize: AtlasSize = AtlasSize()
)

@Serializable
data class Atlas(val frames: Map<String, AtlasFrame>)

/**
 * Flat keyframe arrays: p=[t,x,y,...] r=[t,deg,...] s=[t,sx,sy,...]
 * a=[t,alpha,...] (SpriteRenderer m_Color.a) v=[t,0|1,...] (GameObject m_IsActive)
 */
@Serializable
data class ClipCurves(
    val p: List<Double> = emptyList(),
    val r: List<Double> = emptyList(),
    val s: List<Double> = emptyList(),
    val a: List<Double> = emptyList(),
    val v: List<Double> = emptyList()
)

@Serializable
data class Clip(val name: String, val duration: Double, val paths: Map<String, ClipCurves>)
