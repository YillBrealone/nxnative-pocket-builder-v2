// DmEnvPref.h: one KEY=VALUE line of Documents/env.txt, read and rewritten from the in-game menu.
#import <Foundation/Foundation.h>
#include <stdio.h>
#include <stdlib.h>
#include "DmEnvPref.h"

static NSString *DmEnvPrefPath(void) {
    NSString *doc = NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES).firstObject;
    return doc ? [doc stringByAppendingPathComponent:@"env.txt"] : nil;
}

static NSString *DmEnvPrefText(NSString *path) {
    return path ? [NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:NULL] : nil;
}

static NSString *DmEnvPrefKey(const char *key) {
    return key ? [NSString stringWithUTF8String:key] : nil;
}

// The value main.m takes from one file: its first <prefix> line, comments and blank lines skipped. A
// second line for the same key is ignored there too, because the variable is already set by then.
static NSString *DmEnvPrefValue(NSString *text, NSString *prefix) {
    for (NSString *raw in [text componentsSeparatedByString:@"\n"]) {
        NSString *line = [raw stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
        if (![line hasPrefix:prefix]) continue;
        return [[line substringFromIndex:prefix.length] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
    }
    return nil;
}

static NSString *DmEnvPrefBundledValue(NSString *prefix) {
    NSString *res = NSBundle.mainBundle.resourcePath;
    return res ? DmEnvPrefValue(DmEnvPrefText([res stringByAppendingPathComponent:@"dm/env.txt"]), prefix) : nil;
}

bool dm_env_pref_bool(const char *key, bool fallback) {
    NSString *k = DmEnvPrefKey(key);
    if (!k.length) return fallback;
    const char *e = getenv(key);   // main.m put both env files here already; a front end's own value wins over them
    if (e) return atoi(e) != 0;
    NSString *prefix = [k stringByAppendingString:@"="];
    NSString *value = DmEnvPrefValue(DmEnvPrefText(DmEnvPrefPath()), prefix);   // Documents wins over the bundle
    if (!value) value = DmEnvPrefBundledValue(prefix);
    return value ? atoi(value.UTF8String) != 0 : fallback;
}

void dm_env_pref_set_bool(const char *key, bool on) {
    NSString *k = DmEnvPrefKey(key);
    NSString *path = DmEnvPrefPath();
    if (!k.length || !path) return;
    NSString *prefix = [k stringByAppendingString:@"="];
    NSString *wanted = [prefix stringByAppendingString:on ? @"1" : @"0"];
    NSString *text = DmEnvPrefText(path) ?: @"";
    NSMutableArray<NSString *> *lines = [text componentsSeparatedByString:@"\n"].mutableCopy;
    while (lines.count && [lines.lastObject stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet].length == 0) {
        [lines removeLastObject];   // trailing blank lines and the final newline come back below
    }
    NSUInteger at = NSNotFound;
    for (NSUInteger i = 0; i < lines.count; i++) {
        NSString *line = [lines[i] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
        if ([line hasPrefix:prefix]) { at = i; break; }   // the first line wins at boot, so replace that one
    }
    if (at != NSNotFound) lines[at] = wanted; else [lines addObject:wanted];
    NSString *out = [[lines componentsJoinedByString:@"\n"] stringByAppendingString:@"\n"];
    NSError *error = nil;
    if (![out writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:&error]) {
        fprintf(stderr, "[RED] env: cannot write %s (%s)\n", path.fileSystemRepresentation,
                error.localizedDescription.UTF8String ?: "unknown error");
    }
}
