// The in-game menu's "Swap A/B and X/Y" (GameMenu.swift): which way a physical pad's face buttons are read.
//
// The Switch's face buttons are right A, bottom B, top X, left Y. GameController names most pads by
// position instead (an Xbox pad's buttonA is the bottom one), so pad_apple.h's dm_pad_face() maps every
// non-Nintendo pad by position: the bottom button sends B, the right button A. That is the Switch's own
// layout on the pad, and it is what a player who knows the games expects. A player who reads the letters
// printed on an Xbox pad expects the other way round, so this switch reads such a pad by its labels
// instead: A sends A, B sends B (DmGamepad.m applies it on every button event, so it takes effect at once).
//
// Nintendo pads (Pro Controller, Joy-Con) are label-mapped already and are left alone. The full
// DM_PAD_MAP of the Mac host is not touched by this: where the engine honours it, the two compose.
#include "DmGameMenu.h"
#include "DmEnvPref.h"
#include "dm_input.h"

static int g_swap = -1;   // -1 = not read yet; the row's own choice takes over as soon as it is tapped

bool dm_pad_swap_abxy_state(void) {
    if (g_swap < 0) g_swap = dm_env_pref_bool("DM_PAD_SWAP_ABXY", false) ? 1 : 0;
    return g_swap == 1;
}

void dm_pad_swap_abxy_set(bool on) {
    g_swap = on ? 1 : 0;
    dm_env_pref_set_bool("DM_PAD_SWAP_ABXY", on);   // the next launch starts with the same choice
}

uint64_t dm_pad_swap_face(uint64_t m) {   // A <-> B and X <-> Y; every other button bit passes through
    uint64_t out = m & ~(uint64_t)(DM_BTN_A | DM_BTN_B | DM_BTN_X | DM_BTN_Y);
    if (m & DM_BTN_A) out |= DM_BTN_B;
    if (m & DM_BTN_B) out |= DM_BTN_A;
    if (m & DM_BTN_X) out |= DM_BTN_Y;
    if (m & DM_BTN_Y) out |= DM_BTN_X;
    return out;
}
