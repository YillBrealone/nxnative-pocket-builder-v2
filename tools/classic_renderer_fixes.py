"""Backport the classic renderer's texture-lifetime and sampler fixes into the pinned engine.

The iOS 16/17 (Classic Metal 3) build runs the engine revision that the
compatibility branch pins, `b5ac83de`, whose classic renderer
(`dm/gfx/nvn/nvn_mtl_legacy.inc`) predates a handful of upstream fixes that
matter on a device: a texture can be released while the replay still samples
it, a blit can stay open across a render encoder, and an older Apple GPU
cannot honour a custom sampler border colour.

The fixes below are the upstream ones, taken from the compatibility branch's
own history:

* `2aea0783` nvn/classic: end texture blits before opening render encoders
* `c671cdbb` nvn/classic: retain transient textures through resource declaration
* `18f469c7` nvn/legacy: retain finalized textures while replay still uses them
* `74b1c0e7` nvn/sampler: preserve transparent borders on older Apple GPUs

They are applied as exact edits to the pinned renderer, so the rest of the
pinned engine - and its overlay - stays untouched. Every edit is idempotent:
a tree that already carries a fix is left alone.
"""

from pathlib import Path

# dm/host/Makefile compiles dm/gfx/nvn/nvn_mtl.m, which on iOS includes the legacy/ copy;
# the top-level copy is only used by the oot16 variant. Patch both so neither can drift.
LEGACY_RENDERERS = ("dm/gfx/nvn/legacy/nvn_mtl_legacy.inc", "dm/gfx/nvn/nvn_mtl_legacy.inc")


class OverlayError(RuntimeError):
    """An edit could not be applied: the pinned source moved or differs."""


def _replace(text: str, old: str, new: str, what: str, count: int = 1) -> str:
    found = text.count(old)
    if found != count:
        raise OverlayError(
            f"{what}: expected {count} occurrence(s) of the pinned text, found {found}"
        )
    return text.replace(old, new)


def _apply(text: str, old: str, new: str, what: str, marker: str, count: int = 1) -> str:
    if marker in text:
        return text
    return _replace(text, old, new, what, count)


# --- 2aea0783: end texture blits before opening render encoders ----------------

BLIT_OLD = """static inline id<MTLRenderCommandEncoder> enc_r_begin(MTLRenderPassDescriptor *d) {
    memset(&g_legacy_state, 0, sizeof g_legacy_state);
"""

BLIT_NEW = """static inline id<MTLRenderCommandEncoder> enc_r_begin(MTLRenderPassDescriptor *d) {
    // Resolving an attachment or a draw-time texture can open a blit after
    // the caller's earlier pass boundary. Classic Metal permits only one
    // active encoder on g_cb. End the blit here so its fence orders the draw.
    if (g_blit) {
        m4_end(g_blit);
        g_blit = nil;
    }
    memset(&g_legacy_state, 0, sizeof g_legacy_state);
"""

BLIT_MARKER = "Classic Metal permits only one"


# --- c671cdbb: keep a strong reference until the resource is declared ----------

FAST_RID_OLD = """static inline __attribute__((always_inline)) uint64_t tex_fast_rid(int tid, void **out) {
    if (tid > 0 && tid < g_ntreg && g_treg[tid].ok && legacy_view_current(&g_treg[tid], g_ser_gen, g_treg[tid].view_pkg ? nvn_dirty_now() : 0)) { if (out) *out = g_treg[tid].view; return g_treg[tid].view_rid; }
    id<MTLTexture> t = tex_by_id(tid); if (out) *out = (__bridge void *)t; return t ? legacy_texture_rid(t) : 0;
}
"""

FAST_RID_NEW = """// Keep a strong reference until the caller has declared the resource to Metal.
// A slow lookup may return a newly materialized texture owned only by the return value.
static inline __attribute__((always_inline)) uint64_t tex_fast_rid(int tid, id<MTLTexture> __strong *out) {
    if (tid > 0 && tid < g_ntreg && g_treg[tid].ok && legacy_view_current(&g_treg[tid], g_ser_gen, g_treg[tid].view_pkg ? nvn_dirty_now() : 0)) {
        *out = (__bridge id<MTLTexture>)g_treg[tid].view;
        return g_treg[tid].view_rid;
    }
    *out = tex_by_id(tid);
    return *out ? legacy_texture_rid(*out) : 0;
}
"""

FAST_RID_MARKER = "Keep a strong reference until the caller has declared"

# The three argument encoders that sample or write a texture.
ENCODE_TEX_OLD = """            void *tv = NULL; uint64_t trid = tid ? tex_fast_rid(tid, &tv) : 0; __unsafe_unretained id<MTLTexture> t = (__bridge id<MTLTexture>)tv;
"""

ENCODE_TEX_NEW = """            id<MTLTexture> t = nil; uint64_t trid = tid ? tex_fast_rid(tid, &t) : 0;
"""

ENCODE_IMGA_OLD = """                    void *tv = NULL; (void)tex_fast_rid(tid, &tv);
                    za_atomic_schedule(sink, (__bridge id<MTLTexture>)tv);
"""

ENCODE_IMGA_NEW = """                    id<MTLTexture> t = nil; (void)tex_fast_rid(tid, &t);
                    za_atomic_schedule(sink, t);
"""

FROZEN_TEX_OLD = """                int tid_ = (int)(h & 0xfffff); void *tv_ = NULL; if (tid_) tex_fast_rid(tid_, &tv_); __unsafe_unretained id<MTLTexture> tv = (__bridge id<MTLTexture>)tv_;
"""

FROZEN_TEX_NEW = """                int tid_ = (int)(h & 0xfffff); id<MTLTexture> tv = nil; if (tid_) tex_fast_rid(tid_, &tv);
"""

FEEDBACK_TEX_OLD = """            pthread_mutex_lock(&g_rmu); void *tv = NULL; tex_fast_rid(tid, &tv); id<MTLTexture> t = (__bridge id<MTLTexture>)tv; pthread_mutex_unlock(&g_rmu);
"""

FEEDBACK_TEX_NEW = """            pthread_mutex_lock(&g_rmu); id<MTLTexture> t = nil; tex_fast_rid(tid, &t); pthread_mutex_unlock(&g_rmu);
"""

MISSING_TEX_OLD = """        void *view = NULL; (void)tex_fast_rid(tid, &view);
        id<MTLTexture> texture = (__bridge id<MTLTexture>)view;
"""

MISSING_TEX_NEW = """        id<MTLTexture> texture = nil; (void)tex_fast_rid(tid, &texture);
"""

MISSING_PIPE_OLD = """            void *view = NULL; (void)tex_fast_rid(tid, &view);
            id<MTLTexture> texture = (__bridge id<MTLTexture>)view;
"""

MISSING_PIPE_NEW = """            id<MTLTexture> texture = nil; (void)tex_fast_rid(tid, &texture);
"""

DIAG_TEX_OLD = """    void *outv = NULL, *srcv = NULL;
    (void)tex_fast_rid(tid, &outv); if (src_tid) (void)tex_fast_rid(src_tid, &srcv);
"""

DIAG_TEX_NEW = """    id<MTLTexture> outv = nil, srcv = nil;
    (void)tex_fast_rid(tid, &outv); if (src_tid) (void)tex_fast_rid(src_tid, &srcv);
"""

DIAG_ASSIGN_OLD = """    g_za_diag_out = (__bridge id<MTLTexture>)outv; g_za_diag_src = (__bridge id<MTLTexture>)srcv;
"""

DIAG_ASSIGN_NEW = """    g_za_diag_out = outv; g_za_diag_src = srcv;
"""


# --- 18f469c7: retain finalized textures while replay still uses them ----------

GHOST_DECL_OLD = """static void rp_end(void);
"""

GHOST_DECL_NEW = """static void legacy_ghost_trim_at_commit(void);
static void rp_end(void);
"""

GHOST_COMMIT_OLD = """    rp_flush();
    if (g_blit) { enc_b_end(g_blit); g_blit = nil; }
    up_flush();
    uint64_t fence = defer_submission_prepare_commit();
"""

GHOST_COMMIT_NEW = """    rp_flush();
    if (g_blit) { enc_b_end(g_blit); g_blit = nil; }
    up_flush();
    legacy_ghost_trim_at_commit();
    uint64_t fence = defer_submission_prepare_commit();
"""

GHOST_OLD = """enum { NGHOST = 512 };
static nvn_hmap g_tex_live = {.klen = 8};   // serial \u2192 (void *)1, under g_smu
static nvn_hmap g_ghost = {.klen = 8}; static uint64_t g_ghost_ring[NGHOST]; static unsigned g_ghost_next; static uint64_t g_ghost_puts;
void mtl_tex_init(const tex_t *t) { if (!t->serial) return; pthread_mutex_lock(&g_smu); nvn_hm_put(&g_tex_live, &t->serial, (void *)1); pthread_mutex_unlock(&g_smu); }
static void obj_drop(id o) { if (alias_has(o)) defer_obj_unref(o); else defer_obj_release(o); }   // caller holds g_smu
static __unsafe_unretained id tex_get(uint64_t k) {
    pthread_mutex_lock(&g_smu); __unsafe_unretained id o = hm_get_id(&g_by_serial, &k); if (!o && g_ghost.n) o = hm_get_id(&g_ghost, &k); pthread_mutex_unlock(&g_smu); return o;
}
static void tex_put(uint64_t k, id o) {   // serials from 2^62 up are external textures (mtl_ext_tex), never initialized by the game
    pthread_mutex_lock(&g_smu);
    nvn_hmap *m = k >= (1ull << 62) || nvn_hm_get(&g_tex_live, &k) ? &g_by_serial : &g_ghost;
    id old = hm_get_id(m, &k);
    if (old) obj_drop(old);
    else if (m == &g_ghost) {
        uint64_t *slot = &g_ghost_ring[g_ghost_next++ % NGHOST];
        if (*slot) { id ev = hm_get_id(&g_ghost, slot); if (ev) obj_drop(ev); hm_del_id(&g_ghost, slot); }
        *slot = k; g_ghost_puts++;
    }
    hm_put_id(m, &k, o); g_ser_gen++;
    pthread_mutex_unlock(&g_smu);
}
"""

GHOST_NEW = """enum { NGHOST = 512, GHOST_IDLE = 16, GHOST_IDLE_SUBS = 1024, GHOST_TRIM = 32 };
static nvn_hmap g_tex_live = {.klen = 8};   // serial \u2192 (void *)1, under g_smu
static nvn_hmap g_ghost = {.klen = 8}, g_ghost_use = {.klen = 8};
static uint64_t g_ghost_puts;

typedef struct legacy_ghost_use {
    struct legacy_ghost_use *prev, *next;
    uint64_t serial, frame, submission;
} legacy_ghost_use;

static legacy_ghost_use *g_ghost_lru, *g_ghost_mru;
uint64_t mtl_present_count(void);

void mtl_tex_init(const tex_t *t) { if (!t->serial) return; pthread_mutex_lock(&g_smu); nvn_hm_put(&g_tex_live, &t->serial, (void *)1); pthread_mutex_unlock(&g_smu); }
static void obj_drop(id o) { if (alias_has(o)) defer_obj_unref(o); else defer_obj_release(o); }   // caller holds g_smu

static void legacy_ghost_unlink(legacy_ghost_use *use) {
    if (use->prev) use->prev->next = use->next; else g_ghost_lru = use->next;
    if (use->next) use->next->prev = use->prev; else g_ghost_mru = use->prev;
}

static void legacy_ghost_touch(uint64_t serial) {
    legacy_ghost_use *use = nvn_hm_get(&g_ghost_use, &serial);
    if (!use) {
        use = calloc(1, sizeof(*use));
        if (!use) MDIE("legacy ghost metadata allocation failed");
        use->serial = serial;
        nvn_hm_put(&g_ghost_use, &serial, use);
    } else if (use != g_ghost_mru) {
        legacy_ghost_unlink(use);
    }
    use->frame = mtl_present_count();
    use->submission = atomic_load_explicit(&g_fence, memory_order_relaxed);
    if (use == g_ghost_mru) return;
    use->prev = g_ghost_mru;
    use->next = NULL;
    if (g_ghost_mru) g_ghost_mru->next = use; else g_ghost_lru = use;
    g_ghost_mru = use;
}

static void legacy_ghost_remove(uint64_t serial) {
    legacy_ghost_use *use = nvn_hm_del(&g_ghost_use, &serial);
    if (!use) return;
    legacy_ghost_unlink(use);
    free(use);
    id old = hm_get_id(&g_ghost, &serial);
    if (old) obj_drop(old);
    hm_del_id(&g_ghost, &serial);
    g_ser_gen++;
}

static void legacy_ghost_trim(unsigned budget) {
    uint64_t frame = mtl_present_count();
    uint64_t submission = atomic_load_explicit(&g_fence, memory_order_relaxed);
    while (budget-- && g_ghost.n > NGHOST && g_ghost_lru) {
        legacy_ghost_use *use = g_ghost_lru;
        if (frame - use->frame < GHOST_IDLE &&
            submission - use->submission < GHOST_IDLE_SUBS) break;
        legacy_ghost_remove(use->serial);
    }
}

static void legacy_ghost_trim_at_commit(void) {
    pthread_mutex_lock(&g_smu);
    legacy_ghost_trim(GHOST_TRIM);
    pthread_mutex_unlock(&g_smu);
}

static __unsafe_unretained id tex_get(uint64_t serial) {
    pthread_mutex_lock(&g_smu);
    __unsafe_unretained id object = hm_get_id(&g_by_serial, &serial);
    if (!object && g_ghost.n && (object = hm_get_id(&g_ghost, &serial)))
        legacy_ghost_touch(serial);
    pthread_mutex_unlock(&g_smu);
    return object;
}

static void tex_put(uint64_t serial, id object) {
    pthread_mutex_lock(&g_smu);
    bool live = serial >= (1ull << 62) || nvn_hm_get(&g_tex_live, &serial);
    nvn_hmap *table = live ? &g_by_serial : &g_ghost;
    id old = hm_get_id(table, &serial);
    if (object) {
        if (old != object) {
            if (old) obj_drop(old);
            hm_put_id(table, &serial, object);
            g_ser_gen++;
        }
        if (!live) {
            if (!old) g_ghost_puts++;
            legacy_ghost_touch(serial);
            legacy_ghost_trim(2);
        }
    } else if (old && !live) {
        legacy_ghost_remove(serial);
    } else if (old) {
        obj_drop(old);
        hm_del_id(table, &serial);
        g_ser_gen++;
    }
    pthread_mutex_unlock(&g_smu);
}
"""

GHOST_MARKER = "legacy_ghost_trim_at_commit(void);"


# --- 74b1c0e7: preserve transparent borders on older Apple GPUs ---------------

BORDER_FLAG_OLD = """static id<MTLDevice> g_dev;
"""

BORDER_FLAG_NEW = """static id<MTLDevice> g_dev;
static BOOL g_sampler_border_color;
"""

# The pinned source's own device-abort text is non-ASCII: kept as escapes so this file stays English-only.
BORDER_INIT_OLD = """    g_dev = MTLCreateSystemDefaultDevice();
    if (!g_dev) MDIE("\u6ca1\u6709 Metal \u8bbe\u5907");
"""

BORDER_INIT_NEW = """    g_dev = MTLCreateSystemDefaultDevice();
#if TARGET_OS_OSX
    g_sampler_border_color = [g_dev supportsFamily:MTLGPUFamilyMac2];
#else
    g_sampler_border_color = [g_dev supportsFamily:MTLGPUFamilyApple7];
#endif
    if (!g_dev) MDIE("no Metal device");
"""

BORDER_WRAP_OLD = """static MTLSamplerAddressMode wrapm(int w) {
    switch (w) { case 0: case 7: return MTLSamplerAddressModeClampToEdge; case 1: return MTLSamplerAddressModeRepeat;
        case 3: case 2: return MTLSamplerAddressModeMirrorClampToEdge; case 5: case 4: return MTLSamplerAddressModeClampToBorderColor;
        case 6: return MTLSamplerAddressModeMirrorRepeat; }
    return MTLSamplerAddressModeRepeat;
}
"""

BORDER_WRAP_NEW = """static MTLSamplerAddressMode wrapm(int w, BOOL zero_border) {
    switch (w) { case 0: case 7: return MTLSamplerAddressModeClampToEdge; case 1: return MTLSamplerAddressModeRepeat;
        case 3: case 2: return MTLSamplerAddressModeMirrorClampToEdge;
        case 5: return zero_border ? MTLSamplerAddressModeClampToZero : MTLSamplerAddressModeClampToBorderColor;
        case 4: return MTLSamplerAddressModeClampToBorderColor;
        case 6: return MTLSamplerAddressModeMirrorRepeat; }
    return MTLSamplerAddressModeRepeat;
}
"""

BORDER_MODES_OLD = """    d.sAddressMode = wrapm(p.ws); d.tAddressMode = wrapm(p.wt); d.rAddressMode = wrapm(p.wr);
"""

BORDER_MODES_NEW = ""

BORDER_APPLY_OLD = """    int bn, bw; float k[4]; const uint8_t wrap[3] = {p.ws, p.wt, p.wr};
    int twin = nvn_border(p.border, wrap, p.reduction, &bn, &bw, k);
    d.borderColor = (MTLSamplerBorderColor)bn;
"""

BORDER_APPLY_NEW = """    int bn, bw; float k[4]; const uint8_t wrap[3] = {p.ws, p.wt, p.wr};
    int twin = nvn_border(p.border, wrap, p.reduction, &bn, &bw, k);
    // Older Apple GPUs implement clamp-to-zero but do not support a custom border color.
    // A transparent border can use the hardware zero mode without rewriting the shader.
    BOOL zero_border = !g_sampler_border_color && !memcmp(p.border, nvn_mtl_border[0], sizeof p.border);
    d.sAddressMode = wrapm(p.ws, zero_border);
    d.tAddressMode = wrapm(p.wt, zero_border);
    d.rAddressMode = wrapm(p.wr, zero_border);
    d.borderColor = (MTLSamplerBorderColor)bn;
"""

BORDER_MARKER = "g_sampler_border_color"


# --- swizzle enum-order fix: NVN ZERO ONE R G B A is not Metal Red Green Blue Alpha Zero One ---

SWIZZLE_OLD = """    // Channel swizzle: the view's if set, otherwise the one from texture building; identity builds no view (SMBW's font cache is (1 1 1 R): without the swizzle glyphs become white blocks)
    uint8_t sw[4] = {MTLTextureSwizzleRed, MTLTextureSwizzleGreen, MTLTextureSwizzleBlue, MTLTextureSwizzleAlpha}; int need_sw = 0;
    if (r.has_v && r.v.set_swizzle) memcpy(sw, r.v.swz, 4);
    else if (r.t.set_swz) for (int c = 0; c < 4; c++) sw[c] = (uint8_t)(r.t.swz >> (3 * c) & 7);
    // Format conversion is applied before the builder/view channel selection. RGBX alpha is 1;
    // packed RGB formats may swap red/blue even when the explicit channel selection is identity.
    static int format_swizzle = -1;
    if (format_swizzle < 0) { const char *e = getenv("DM_NVN_FORMAT_SWIZZLE"); format_swizzle = e ? strcmp(e, "0") != 0 : DM_GAME_PROGRAM_ID == 0x010015100B514000ull; }
    uint8_t format_sw[4] = {NVN_SWZ_R, NVN_SWZ_G, NVN_SWZ_B, NVN_SWZ_A}; uint32_t ignored_pf;
    if (format_swizzle && !nvn_fmt_to_mtl(r.has_v && r.v.set_format ? r.v.format : r.t.d.format, &ignored_pf, format_sw)) nvn_fmt_to_mtl(r.t.d.format, &ignored_pf, format_sw);
    for (int c = 0; c < 4; c++) {
        if (sw[c] > MTLTextureSwizzleAlpha) sw[c] = (uint8_t)(MTLTextureSwizzleRed + c);
        if (sw[c] >= MTLTextureSwizzleRed) sw[c] = format_sw[sw[c] - MTLTextureSwizzleRed];
        if (sw[c] != MTLTextureSwizzleRed + c) need_sw = 1;
    }
    if (format_swizzle) { static unsigned reports; int changed = 0; for (int c = 0; c < 4; c++) changed |= format_sw[c] != NVN_SWZ_R + c;
        if (changed && reports++ < 16) MLOG("[color] \u683c\u5f0f\u901a\u9053\u4fee\u6b63 tid=%d nvn=%#x view=%#x \u6700\u7ec8=%u,%u,%u,%u", tid, r.t.d.format, r.has_v && r.v.set_format ? r.v.format : 0, sw[0],sw[1],sw[2],sw[3]); }
"""

SWIZZLE_NEW = """    // Channel swizzle: the view's if set, otherwise the one from texture building; identity builds no view (SMBW's font cache is (1 1 1 R): without the swizzle glyphs become white blocks)
    // NVN names its swizzle sources ZERO ONE R G B A = 0..5 while MTLTextureSwizzle names them Red Green Blue Alpha Zero One = 0..5. Every source code is
    // translated into Metal's order here: the identity mapping once reached MTLTextureSwizzleChannelsMake as Blue Alpha Zero One, so every sampled texture
    // came out channel-scrambled, and a three-component one (RG11B10Float, which has no alpha to give) faulted the GPU on every sample - Lucky Tower
    // Ultimate drew its menu black with the music playing. Zero and One stay legal outputs; only a channel select is remapped through the format below.
    static const uint8_t swz_nvn_to_mtl[6] = { MTLTextureSwizzleZero, MTLTextureSwizzleOne, MTLTextureSwizzleRed, MTLTextureSwizzleGreen, MTLTextureSwizzleBlue, MTLTextureSwizzleAlpha };
    uint8_t sw[4] = {MTLTextureSwizzleRed, MTLTextureSwizzleGreen, MTLTextureSwizzleBlue, MTLTextureSwizzleAlpha}; int need_sw = 0;
    if (r.has_v && r.v.set_swizzle) for (int c = 0; c < 4; c++) sw[c] = (uint8_t)(r.v.swz[c] < 6 ? swz_nvn_to_mtl[r.v.swz[c]] : MTLTextureSwizzleRed + c);
    else if (r.t.set_swz) for (int c = 0; c < 4; c++) { unsigned raw = r.t.swz >> (3 * c) & 7; sw[c] = (uint8_t)(raw < 6 ? swz_nvn_to_mtl[raw] : MTLTextureSwizzleRed + c); }
    // Format conversion is applied before the builder/view channel selection. RGBX alpha is 1;
    // packed RGB formats may swap red/blue even when the explicit channel selection is identity.
    static int format_swizzle = -1;
    if (format_swizzle < 0) { const char *e = getenv("DM_NVN_FORMAT_SWIZZLE"); format_swizzle = e ? strcmp(e, "0") != 0 : DM_GAME_PROGRAM_ID == 0x010015100B514000ull; }
    uint8_t format_sw[4] = {MTLTextureSwizzleRed, MTLTextureSwizzleGreen, MTLTextureSwizzleBlue, MTLTextureSwizzleAlpha}; uint32_t ignored_pf; uint8_t nvn_sw[4];
    if (format_swizzle && nvn_fmt_to_mtl(r.has_v && r.v.set_format ? r.v.format : r.t.d.format, &ignored_pf, nvn_sw)) {
        for (int c = 0; c < 4; c++) format_sw[c] = (uint8_t)(nvn_sw[c] < 6 ? swz_nvn_to_mtl[nvn_sw[c]] : MTLTextureSwizzleRed + c);
    } else if (format_swizzle && nvn_fmt_to_mtl(r.t.d.format, &ignored_pf, nvn_sw)) {
        for (int c = 0; c < 4; c++) format_sw[c] = (uint8_t)(nvn_sw[c] < 6 ? swz_nvn_to_mtl[nvn_sw[c]] : MTLTextureSwizzleRed + c);
    }
    for (int c = 0; c < 4; c++) {
        if (sw[c] <= MTLTextureSwizzleAlpha) sw[c] = format_sw[sw[c]];   // a channel select reads where the format stores it; Zero and One pass through
        if (sw[c] != MTLTextureSwizzleRed + c) need_sw = 1;
    }
    if (format_swizzle) { static unsigned reports; int changed = 0; for (int c = 0; c < 4; c++) changed |= format_sw[c] != MTLTextureSwizzleRed + c;
        if (changed && reports++ < 16) MLOG("[color] \u683c\u5f0f\u901a\u9053\u4fee\u6b63 tid=%d nvn=%#x view=%#x \u6700\u7ec8=%u,%u,%u,%u", tid, r.t.d.format, r.has_v && r.v.set_format ? r.v.format : 0, sw[0],sw[1],sw[2],sw[3]); }
"""

SWIZZLE_MARKER = "swz_nvn_to_mtl"


def apply_classic_renderer_fixes(engine_dir: Path) -> list[str]:
    """Port the classic renderer's texture-lifetime and sampler fixes into a pinned tree."""
    notes: list[str] = []
    for rel in LEGACY_RENDERERS:
        path = engine_dir / rel
        if not path.is_file():
            notes.append(f"{rel}: no classic renderer in this tree, nothing to port")
            continue
        notes.extend(_apply_renderer_fixes(rel, path))
    return notes


def _apply_renderer_fixes(rel: str, path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    notes: list[str] = []

    text = _apply(text, BLIT_OLD, BLIT_NEW, "blit before render encoder", BLIT_MARKER)
    notes.append("texture blits end before a render encoder opens")

    strong = FAST_RID_MARKER not in text
    if strong:
        text = _replace(text, FAST_RID_OLD, FAST_RID_NEW, "tex_fast_rid")
        text = _replace(text, ENCODE_TEX_OLD, ENCODE_TEX_NEW, "encoded texture binding", count=3)
        text = _replace(text, ENCODE_IMGA_OLD, ENCODE_IMGA_NEW, "atomic image binding")
        text = _replace(text, FROZEN_TEX_OLD, FROZEN_TEX_NEW, "frozen pass texture")
        text = _replace(text, FEEDBACK_TEX_OLD, FEEDBACK_TEX_NEW, "feedback texture")
        text = _replace(text, MISSING_TEX_OLD, MISSING_TEX_NEW, "missing fragment binding diagnostic")
        text = _replace(text, MISSING_PIPE_OLD, MISSING_PIPE_NEW, "missing pipeline binding diagnostic")
        text = _replace(text, DIAG_TEX_OLD, DIAG_TEX_NEW, "zero-image diagnostic")
        text = _replace(text, DIAG_ASSIGN_OLD, DIAG_ASSIGN_NEW, "zero-image diagnostic")
    notes.append("a texture keeps a strong reference until Metal has been told about it")

    if GHOST_MARKER not in text:
        text = _replace(text, GHOST_DECL_OLD, GHOST_DECL_NEW, "ghost trim declaration")
        text = _replace(text, GHOST_COMMIT_OLD, GHOST_COMMIT_NEW, "ghost trim at commit")
        text = _replace(text, GHOST_OLD, GHOST_NEW, "ghost texture table")
    notes.append("a finalized texture is kept while the replay still samples it")

    if SWIZZLE_MARKER not in text:
        text = _replace(text, SWIZZLE_OLD, SWIZZLE_NEW, "swizzle enum-order fix")
    notes.append("swizzle source codes are translated from NVN order into Metal order before any view is made")

    if BORDER_MARKER not in text:
        text = _replace(text, BORDER_FLAG_OLD, BORDER_FLAG_NEW, "sampler border flag")
        text = _replace(text, BORDER_INIT_OLD, BORDER_INIT_NEW, "sampler border capability")
        text = _replace(text, BORDER_WRAP_OLD, BORDER_WRAP_NEW, "sampler address mode")
        text = _replace(text, BORDER_MODES_OLD, BORDER_MODES_NEW, "sampler address modes")
        text = _replace(text, BORDER_APPLY_OLD, BORDER_APPLY_NEW, "sampler border colour")
    notes.append("a transparent sampler border survives on an older Apple GPU")

    path.write_text(text, encoding="utf-8")
    return [f"{rel}: " + note for note in notes]
