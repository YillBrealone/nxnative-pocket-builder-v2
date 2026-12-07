// The in-game menu's "Skip the start screen next time" (GameMenu.swift): the one place a player can
// choose, without a computer, whether the next start shows the settings screen.
//
// DM_LAUNCHER is read from the process environment just before the settings screen would open
// (Launcher.swift), and main.m fills that environment from Documents/env.txt first, then from the
// app's bundled dm/env.txt. This file writes the Documents line, so the choice needs no rebuild and
// survives an update of the app: 0 skips the settings screen, 1 shows it.
//
// Only that one line is touched. Every other line, comment and the order of the player's env.txt are
// kept, and a file that does not exist yet is created with the single line.
#import <Foundation/Foundation.h>
#include <stdio.h>
#import "DmGameMenu.h"

static NSString *DmLauncherEnvPath(void) {
    NSString *doc = NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES).firstObject;
    return doc ? [doc stringByAppendingPathComponent:@"env.txt"] : nil;
}

static NSString *DmLauncherText(NSString *path) {
    return path ? [NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:NULL] : nil;
}

// The value main.m takes from one file: its first DM_LAUNCHER line, comments skipped. A second line
// for the same key is ignored there too, because the variable is already in the environment by then.
static NSString *DmLauncherValue(NSString *text) {
    for (NSString *raw in [text componentsSeparatedByString:@"\n"]) {
        NSString *line = [raw stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
        if (![line hasPrefix:@"DM_LAUNCHER="]) continue;
        return [[line substringFromIndex:@"DM_LAUNCHER=".length] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
    }
    return nil;
}

static NSString *DmLauncherBundledValue(void) {
    NSString *res = NSBundle.mainBundle.resourcePath;
    return res ? DmLauncherValue(DmLauncherText([res stringByAppendingPathComponent:@"dm/env.txt"])) : nil;
}

static BOOL DmLauncherSkipped(void) {
    NSString *value = DmLauncherValue(DmLauncherText(DmLauncherEnvPath()));
    if (!value) value = DmLauncherBundledValue();   // Documents/env.txt wins, as it does at boot
    return value != nil && [value isEqualToString:@"0"];
}

bool dm_launcher_skip_state(void) { return DmLauncherSkipped() ? true : false; }

void dm_launcher_skip_set(bool skip) {
    NSString *path = DmLauncherEnvPath();
    if (!path) return;
    NSString *text = DmLauncherText(path) ?: @"";
    NSMutableArray<NSString *> *lines = [text componentsSeparatedByString:@"\n"].mutableCopy;
    while (lines.count && [lines.lastObject stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet].length == 0) {
        [lines removeLastObject];   // trailing blank lines and the final newline come back below
    }
    NSString *wanted = skip ? @"DM_LAUNCHER=0" : @"DM_LAUNCHER=1";
    NSUInteger at = NSNotFound;
    for (NSUInteger i = 0; i < lines.count; i++) {
        NSString *line = [lines[i] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
        if ([line hasPrefix:@"DM_LAUNCHER="]) { at = i; break; }   // the first line wins, so replace that one
    }
    if (at != NSNotFound) lines[at] = wanted; else [lines addObject:wanted];
    NSString *out = [[lines componentsJoinedByString:@"\n"] stringByAppendingString:@"\n"];
    NSError *error = nil;
    if (![out writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:&error]) {
        fprintf(stderr, "[RED] launcher: cannot write %s (%s)\n", path.fileSystemRepresentation,
                error.localizedDescription.UTF8String ?: "unknown error");
    }
}
