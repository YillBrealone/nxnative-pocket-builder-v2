// One KEY=VALUE line of the app's Documents/env.txt, read and rewritten from the in-game menu.
//
// main.m reads Documents/env.txt, then the bundled dm/env.txt, and puts both in the process
// environment before the game starts, so getenv() already holds the value the game uses and
// dm_env_pref_bool() shows it. Writing is the other half: the row a player taps has to change what the
// next launch does, with no rebuild and no computer, so the line goes back into Documents/env.txt -
// the file that wins over the bundled one. Only that line is touched; every other line, comment and
// the order of the player's settings stay, and a missing file is created with the single line.
//
// Shared by DmLauncherPref.m (DM_LAUNCHER) and DmPadSwap.m (DM_PAD_SWAP_ABXY), which each add one
// small wrapper so a tree that enables one feature never needs the other's file.
#pragma once
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

// The value the game runs with: the process environment (the launch environment and both env files, as
// main.m applied them), else the first <key>= line of Documents/env.txt, then of dm/env.txt; `fallback`
// when nothing sets it. `0` and anything else atoi() reads as 0 is false, so `off` reads as off.
bool dm_env_pref_bool(const char *key, bool fallback);

// Rewrites the first <key>= line of Documents/env.txt to <key>=1 or <key>=0, or adds it at the end,
// and creates the file when it is not there yet. A write that fails is logged to stderr.
void dm_env_pref_set_bool(const char *key, bool on);

#ifdef __cplusplus
}
#endif
