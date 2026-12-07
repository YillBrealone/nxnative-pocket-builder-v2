// The in-game menu's "Skip the start screen next time" (GameMenu.swift): the one place a player can
// choose, without a computer, whether the next start shows the settings screen.
//
// Launcher.swift skips the screen when DM_LAUNCHER is 0, and main.m puts Documents/env.txt in the
// environment before that, so this row shows what the next launch will do and writes the same line
// back with DmEnvPref.h: 0 skips the settings screen, 1 shows it. No rebuild, and an update of the app
// keeps the choice.
#include "DmGameMenu.h"
#include "DmEnvPref.h"

bool dm_launcher_skip_state(void) { return !dm_env_pref_bool("DM_LAUNCHER", true); }   // unset = the screen shows
void dm_launcher_skip_set(bool skip) { dm_env_pref_set_bool("DM_LAUNCHER", !skip); }
