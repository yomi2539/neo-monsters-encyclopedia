package com.neomonsters.data

import com.neomonsters.anim.fetchJson
import kotlinx.serialization.Serializable

/** A monster's idle/attack clips, consolidated per art id. */
@Serializable
data class ClipBundle(val idle: Clip? = null, val attack: Clip? = null)

/**
 * One shard of the consolidated data bundles. Keys:
 *  - pedia:  pedia entry id  -> PediaDetail
 *  - rigs:   art id          -> Rig
 *  - atlas:  art id          -> Atlas
 *  - clips:  art id          -> ClipBundle (idle/attack)
 */
@Serializable
data class ShardData(
    val pedia: Map<String, PediaDetail> = emptyMap(),
    val rigs: Map<String, Rig> = emptyMap(),
    val atlas: Map<String, Atlas> = emptyMap(),
    val clips: Map<String, ClipBundle> = emptyMap()
)

object AssetBundles {
    private val cache = mutableMapOf<Int, ShardData>()

    /** Load (and memoise) the shard that holds the assets for [bucket]. */
    suspend fun loadShard(bucket: Int): ShardData {
        cache[bucket]?.let { return it }
        val data = fetchJson("data/shard_$bucket.json", ShardData.serializer())
        cache[bucket] = data
        return data
    }
}
