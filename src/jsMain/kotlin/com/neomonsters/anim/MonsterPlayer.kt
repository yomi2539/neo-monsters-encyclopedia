package com.neomonsters.anim

import com.neomonsters.data.AssetBundles
import com.neomonsters.data.Atlas
import com.neomonsters.data.AtlasFrame
import com.neomonsters.data.CatalogEntry
import com.neomonsters.data.Clip
import com.neomonsters.data.ClipCurves
import com.neomonsters.data.Rig
import com.neomonsters.data.RigNode
import kotlinx.browser.document
import kotlinx.browser.window
import kotlinx.coroutines.await
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.KSerializer
import kotlinx.serialization.json.Json
import org.w3c.dom.CanvasRenderingContext2D
import org.w3c.dom.HTMLImageElement
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlin.js.Promise
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

private val json = Json { ignoreUnknownKeys = true }

/**
 * In production the rig/atlas/sheet/clip assets live behind a Cloudflare Pages
 * Function (functions/token.js + functions/asset/[[path]].js) that only returns
 * them when the request carries a short-lived, IP-bound HMAC token. The token is
 * fetched from /token once and appended as ?sig=&exp= to every asset URL.
 *
 * Locally, serve.py serves build/site openly and index.html leaves
 * window.__GATEWAY unset, so resolve() is a pass-through and nothing changes.
 */
private object Gateway {
    private var sig: String? = null
    private var exp: Long = 0

    fun enabled(): Boolean = window.asDynamic().__GATEWAY == true

    /** Open paths (catalog.json, the bundle) pass through; only data/ & sheets/ are gated. */
    suspend fun resolve(path: String): String {
        if (!enabled()) return path
        if (!path.startsWith("data/") && !path.startsWith("sheets/")) return path
        val nowSec = ((window.asDynamic().Date.now()) as Double / 1000.0).toLong()
        if (sig == null || nowSec >= exp - 10) {
            val resp = (window.asDynamic().fetch("/token") as Promise<dynamic>).await<dynamic>()
            val body = (resp.json() as Promise<dynamic>).await<dynamic>()
            sig = body.sig as String
            exp = (body.exp as Double).toLong()
        }
        return "/asset/$path?sig=$sig&exp=$exp"
    }
}

suspend fun <T> fetchJson(path: String, serializer: KSerializer<T>): T {
    val url = Gateway.resolve(path)
    val response = (window.asDynamic().fetch(url) as Promise<dynamic>).await<dynamic>()
    if (response.ok != true) error("HTTP ${response.status} for $url")
    val text: String = (response.text() as Promise<String>).await()
    return json.decodeFromString(serializer, text)
}

suspend fun loadImage(src: String): HTMLImageElement = suspendCancellableCoroutine { continuation ->
    val img = document.createElement("img") as HTMLImageElement
    img.onload = { continuation.resume(img) }
    img.onerror = { _, _, _, _, _ ->
        continuation.resumeWithException(IllegalStateException("image load failed: $src"))
    }
    img.src = src
}

/**
 * A node's resolved state for one instant: local TRS (clip-overridden), plus the
 * inherited alpha and visibility that the game's float curves drive.
 */
private class NodeState(
    var x: Double, var y: Double, var ang: Double, var sx: Double, var sy: Double,
    var alpha: Double, var visible: Boolean
)

/** Row-major 2x3 affine: [a, c, e, b, d, f] mapping (x,y) -> (ax+cy+e, bx+dy+f). */
private typealias Mat = DoubleArray

private fun matMul(a: Mat, b: Mat): Mat = doubleArrayOf(
    a[0] * b[0] + a[1] * b[3], a[0] * b[1] + a[1] * b[4], a[0] * b[2] + a[1] * b[5] + a[2],
    a[3] * b[0] + a[4] * b[3], a[3] * b[1] + a[4] * b[4], a[3] * b[2] + a[4] * b[5] + a[5]
)

/** Unity local transform: translate * rotateZ * scale, y-up. */
private fun localMatrix(s: NodeState): Mat {
    val rad = s.ang * PI / 180.0
    val c = cos(rad)
    val sn = sin(rad)
    return doubleArrayOf(c * s.sx, -sn * s.sy, s.x, sn * s.sx, c * s.sy, s.y)
}

class LoadedMonster(
    val rig: Rig,
    val sheet: HTMLImageElement,
    val frames: Map<String, AtlasFrame>,
    val idle: Clip?,
    val attack: Clip?
) {
    /**
     * Nodes that actually draw, in the game's paint order.
     *
     * Character.Start offsets every SpriteRenderer by a per-character constant,
     * so within one rig the relative order is just m_SortingOrder. Unity breaks
     * ties by renderer registration order, which for a freshly instantiated
     * prefab is the pre-order hierarchy walk — that is our node index.
     */
    val drawOrder: List<RigNode> = rig.nodes
        .filter { it.frame != null && frames.containsKey(it.frame.lowercase()) }
        .sortedWith(compareBy({ it.order ?: 0 }, { it.i }))

    /** Unity units per atlas pixel — Sprite.Create(..., pixelsPerUnit = ppp). */
    val unit: Double = if (rig.ppp > 0.0) 1.0 / rig.ppp else 1.0

    val restPose: Pose = poseAt(this, 0.0, idle)

    /**
     * World units spanned by one atlas texel, at whichever part magnifies most.
     *
     * `unit` alone is not that number: every node carries its own accumulated
     * scale, and rigs routinely shrink a large sheet down (or blow a small one
     * up) on the way to the pose. Drawing at `k` world-units-to-pixels therefore
     * resamples the sheet by `k * texel`, so capping `k` at `1 / texel` is what
     * keeps the sharpest part at or below its native resolution.
     *
     * Taken from the rest pose: framing must not wobble mid-clip, and the neutral
     * pose is the same one the grid cards draw.
     */
    val texel: Double = run {
        var widest = 0.0
        for (node in drawOrder) {
            val m = restPose.mats[node.i]
            widest = max(widest, max(hypot(m[0], m[3]), hypot(m[1], m[4])))
        }
        if (widest > 0.0) unit * widest else unit
    }

    /** Framing is computed over the whole clip so playback doesn't rescale. */
    val bounds: DoubleArray = run {
        val clip = idle ?: attack
        val poses = mutableListOf(restPose)
        if (clip != null && clip.duration > 0.0) {
            for (i in 1..12) poses.add(poseAt(this, clip.duration * i / 12.0, clip))
        }
        boundsOf(this, poses)
    }
}

/** World matrices plus per-node alpha/visibility for one instant. */
class Pose(val mats: Array<Mat>, val alpha: DoubleArray, val visible: BooleanArray)

private fun sampleCurve(arr: List<Double>, t: Double, stride: Int): DoubleArray? {
    val n = arr.size / stride
    if (n == 0) return null
    val values = DoubleArray(stride - 1)
    if (n == 1 || t <= arr[0]) {
        for (j in values.indices) values[j] = arr[1 + j]
        return values
    }
    val last = n - 1
    if (t >= arr[last * stride]) {
        for (j in values.indices) values[j] = arr[last * stride + 1 + j]
        return values
    }
    var i = 0
    while (i < last - 1 && arr[(i + 1) * stride] < t) i++
    val t0 = arr[i * stride]
    val t1 = arr[(i + 1) * stride]
    val f = if (t1 > t0) (t - t0) / (t1 - t0) else 0.0
    for (j in values.indices) {
        val a = arr[i * stride + 1 + j]
        val b = arr[(i + 1) * stride + 1 + j]
        values[j] = a + (b - a) * f
    }
    return values
}

/**
 * Rotation needs shortest-path interpolation: the extractor reduces Unity's
 * quaternion keys to signed degrees, and Unity slerps between the quaternions,
 * so a pair straddling +/-180 must take the short way round.
 */
private fun sampleAngle(arr: List<Double>, t: Double): Double? {
    val n = arr.size / 2
    if (n == 0) return null
    if (n == 1 || t <= arr[0]) return arr[1]
    val last = n - 1
    if (t >= arr[last * 2]) return arr[last * 2 + 1]
    var i = 0
    while (i < last - 1 && arr[(i + 1) * 2] < t) i++
    val t0 = arr[i * 2]
    val t1 = arr[(i + 1) * 2]
    val a0 = arr[i * 2 + 1]
    var delta = arr[(i + 1) * 2 + 1] - a0
    if (delta > 180.0) delta -= 360.0
    if (delta < -180.0) delta += 360.0
    val f = if (t1 > t0) (t - t0) / (t1 - t0) else 0.0
    return a0 + delta * f
}

/**
 * Rebuild the rig at time `t`. Clip curves REPLACE the prefab's local values
 * (Unity Animation semantics), then the hierarchy is composed. Alpha and
 * visibility inherit down the tree the way GameObject.activeInHierarchy does.
 */
fun poseAt(monster: LoadedMonster, time: Double, clip: Clip?): Pose {
    val nodes = monster.rig.nodes
    val curves: Map<String, ClipCurves>? = clip?.paths
    val mats = arrayOfNulls<Mat>(nodes.size)
    val alpha = DoubleArray(nodes.size) { 1.0 }
    val visible = BooleanArray(nodes.size) { true }

    // Duplicate sibling names produce identical paths (e.g. two "hipchain"
    // under one hip). Unity resolves such a path with Transform.Find, i.e.
    // first match in hierarchy order wins. Animate only that node so the
    // others keep their rest pose instead of teleporting onto it.
    val seenPaths = HashSet<String>()
    for (node in nodes) {
        val state = NodeState(node.x, node.y, node.ang, node.sx, node.sy, 1.0, true)
        val path = node.path
        val curve = if (path != null && seenPaths.add(path)) curves?.get(path) else null
        if (curve != null) {
            sampleCurve(curve.p, time, 3)?.let { state.x = it[0]; state.y = it[1] }
            sampleAngle(curve.r, time)?.let { state.ang = it }
            sampleCurve(curve.s, time, 3)?.let { state.sx = it[0]; state.sy = it[1] }
            sampleCurve(curve.a, time, 2)?.let { state.alpha = it[0] }
            sampleCurve(curve.v, time, 2)?.let { state.visible = it[0] >= 0.5 }
        }
        val local = localMatrix(state)
        val p = node.parent
        mats[node.i] = if (p < 0) local else matMul(mats[p]!!, local)
        alpha[node.i] = state.alpha * (if (p < 0) 1.0 else alpha[p])
        visible[node.i] = state.visible && (p < 0 || visible[p])
    }
    @Suppress("UNCHECKED_CAST")
    return Pose(mats as Array<Mat>, alpha, visible)
}

/**
 * The sprite's content quad in its node's local space (y-up, Unity units).
 * Returns [left, top, width, height], `top` being above `top - height`.
 *
 * The runtime builds the sprite as
 *     Sprite.Create(texture, GetUnityRectForFrame(atlas, frame), pivot, ppu)
 * where GetUnityRectForFrame returns only the packed `frame` rect. Unity
 * normalizes the pivot against THAT rect, and Character.Start calls
 * CheckSprite(false, false) so DataSprite.AdjustPosition never runs — meaning
 * the trim metadata (sourceSize / spriteSourceSize) is deliberately ignored.
 */
private fun quadOf(frame: AtlasFrame, align: List<Double>?, unit: Double): DoubleArray {
    val ax = align?.getOrNull(0) ?: 0.5
    val ay = align?.getOrNull(1) ?: 0.5
    val w = frame.frame.w * unit
    val h = frame.frame.h * unit
    return doubleArrayOf(-ax * w, (1.0 - ay) * h, w, h)
}

fun boundsOf(monster: LoadedMonster, poses: List<Pose>): DoubleArray {
    var minX = Double.POSITIVE_INFINITY
    var minY = Double.POSITIVE_INFINITY
    var maxX = Double.NEGATIVE_INFINITY
    var maxY = Double.NEGATIVE_INFINITY
    for (pose in poses) {
        for (node in monster.drawOrder) {
            if (!pose.visible[node.i]) continue
            val frame = monster.frames[node.frame!!.lowercase()] ?: continue
            val q = quadOf(frame, node.align, monster.unit)
            val m = pose.mats[node.i]
            val corners = arrayOf(
                doubleArrayOf(q[0], q[1]), doubleArrayOf(q[0] + q[2], q[1]),
                doubleArrayOf(q[0] + q[2], q[1] - q[3]), doubleArrayOf(q[0], q[1] - q[3])
            )
            for (c in corners) {
                val wx = m[0] * c[0] + m[1] * c[1] + m[2]
                val wy = m[3] * c[0] + m[4] * c[1] + m[5]
                minX = min(minX, wx); maxX = max(maxX, wx)
                minY = min(minY, wy); maxY = max(maxY, wy)
            }
        }
    }
    if (minX > maxX) return doubleArrayOf(0.0, 0.0, 1.0, 1.0)
    return doubleArrayOf(minX, minY, maxX, maxY)
}

class AssetCache(private val maxMonsters: Int = 90) {
    private val cache = LinkedHashMap<String, LoadedMonster>()

    suspend fun get(entry: CatalogEntry): LoadedMonster? {
        cache.remove(entry.id)?.let { cache[entry.id] = it; return it }
        if (!entry.hasArt) return null
        return try {
            // New layout: rig/atlas/clips live inside data/shard_<n>.json, sheet stays as sheets/<art>.png.
            // Old layout fallback (entry.rig contains "/") keeps direct fetch for backward compat.
            val isShardMode = entry.rig != null && !entry.rig.contains("/")
            val rig: Rig
            val atlas: Atlas
            val idle: Clip?
            val attack: Clip?
            if (isShardMode) {
                val artId = entry.artId ?: entry.rig
                val shardData = AssetBundles.loadShard(entry.shard)
                rig = shardData.rigs[artId] ?: error("rig missing for $artId in shard ${entry.shard}")
                atlas = shardData.atlas[artId] ?: error("atlas missing for $artId in shard ${entry.shard}")
                val bundle = shardData.clips[artId]
                idle = bundle?.idle
                attack = bundle?.attack
            } else {
                rig = fetchJson(entry.rig!!, Rig.serializer())
                atlas = fetchJson(entry.atlas!!, Atlas.serializer())
                idle = entry.idle?.let { fetchJson(it, Clip.serializer()) }
                attack = entry.attack?.let { fetchJson(it, Clip.serializer()) }
            }
            val sheet = loadImage(Gateway.resolve(entry.sheet!!))
            val frames = atlas.frames.entries.associate { it.key.lowercase() to it.value }
            val loaded = LoadedMonster(rig, sheet, frames, idle, attack)
            cache[entry.id] = loaded
            while (cache.size > maxMonsters) cache.remove(cache.keys.first())
            loaded
        } catch (t: Throwable) {
            console.error("load failed for ${entry.id}: $t")
            null
        }
    }
}

const val MAX_MAGNIFICATION: Double=1.0
fun drawMonster(
    ctx: CanvasRenderingContext2D,
    monster: LoadedMonster,
    pose: Pose,
    bounds: DoubleArray,
    canvasWidth: Double,
    canvasHeight: Double,
    padding: Double = 8.0
) {
    ctx.setTransform(1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    ctx.globalAlpha = 1.0
    ctx.clearRect(0.0, 0.0, canvasWidth, canvasHeight)

    val boxW = max(1e-6, bounds[2] - bounds[0])
    val boxH = max(1e-6, bounds[3] - bounds[1])
    var k = min((canvasWidth - padding * 2) / boxW, (canvasHeight - padding * 2) / boxH)
    if ( monster.texel > 0.0) k = min(k, MAX_MAGNIFICATION / monster.texel)
    val ox = (canvasWidth - boxW * k) / 2.0 - bounds[0] * k
    val oy = (canvasHeight - boxH * k) / 2.0 + bounds[3] * k

    for (node in monster.drawOrder) {
        if (!pose.visible[node.i]) continue
        val a = pose.alpha[node.i]
        if (a <= 0.004) continue
        val frame = monster.frames[node.frame!!.lowercase()] ?: continue
        val q = quadOf(frame, node.align, monster.unit)
        val m = pose.mats[node.i]
        // Map image-space (u right, v down) -> world -> screen, folded into one
        // affine so the crop can be blitted with a single drawImage.
        val originX = ox + k * (m[0] * q[0] + m[1] * q[1] + m[2])
        val originY = oy - k * (m[3] * q[0] + m[4] * q[1] + m[5])
        ctx.setTransform(k * m[0], -k * m[3], -k * m[1], k * m[4], originX, originY)
        ctx.globalAlpha = a
        val r = frame.frame
        ctx.drawImage(
            monster.sheet,
            r.x.toDouble(), r.y.toDouble(), r.w.toDouble(), r.h.toDouble(),
            0.0, 0.0, q[2], q[3]
        )
    }
    ctx.setTransform(1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    ctx.globalAlpha = 1.0
}
