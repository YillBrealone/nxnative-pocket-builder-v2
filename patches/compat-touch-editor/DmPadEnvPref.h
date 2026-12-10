// The in-game Settings of the Classic (iOS 16/17) build writes the few choices the game reads from
// Documents/env.txt, the same file main.m puts into the environment before the game starts. This is the
// Classic counterpart of patches/env-prefs/DmEnvPref.h: the newer engines get that file from GameMenu.swift,
// the Classic host has no in-game menu of its own, so the Touch Controls editor's Settings panel carries it.
//
// One KEY=VALUE line per key, edited in place and written back atomically. Reading never creates the file.
#import <Foundation/Foundation.h>

static NSString *dm_pad_env_path(void) {
    NSString *docs = NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES).firstObject;
    return docs ? [docs stringByAppendingPathComponent:@"env.txt"] : nil;
}

// The value the next start will see: what the file says, else the caller's fallback.
static NSString *dm_pad_env_get(NSString *key, NSString *fallback) {
    NSString *path = dm_pad_env_path();
    NSString *text = path ? [NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:NULL] : nil;
    if (text) {
        for (NSString *raw in [text componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet]) {
            NSString *line = [raw stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
            if (!line.length || [line hasPrefix:@"#"]) continue;
            NSRange eq = [line rangeOfString:@"="];
            if (eq.location == NSNotFound) continue;
            NSString *k = [[line substringToIndex:eq.location] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
            if (![k isEqualToString:key]) continue;
            return [[line substringFromIndex:eq.location + 1] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
        }
    }
    return fallback;
}

static BOOL dm_pad_env_get_bool(NSString *key, BOOL fallback) {
    NSString *v = dm_pad_env_get(key, nil);
    if (!v.length) return fallback;
    return v.intValue != 0;
}

// Writes KEY=VALUE (or removes the line when value is nil), keeping every other line as it was. Returns NO, and
// changes nothing, when the file cannot be written; the panel simply states that the choice was not saved.
static BOOL dm_pad_env_set(NSString *key, NSString *value) {
    NSString *path = dm_pad_env_path();
    if (!path) return NO;
    NSString *text = [NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:NULL];
    NSMutableArray<NSString *> *lines = text.length ? [[text componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet] mutableCopy] : [NSMutableArray array];
    NSMutableArray<NSString *> *out = [NSMutableArray arrayWithCapacity:lines.count + 1];
    BOOL placed = NO;
    for (NSString *raw in lines) {
        NSString *line = [raw stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
        NSRange eq = [line rangeOfString:@"="];
        BOOL mine = line.length && ![line hasPrefix:@"#"] && eq.location != NSNotFound &&
            [[[line substringToIndex:eq.location] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet] isEqualToString:key];
        if (!mine) { if (raw.length || out.count == 0) [out addObject:raw]; continue; }
        if (value && !placed) { [out addObject:[NSString stringWithFormat:@"%@=%@", key, value]]; placed = YES; }
    }
    while (out.count && !out.lastObject.length) [out removeLastObject];
    if (value && !placed) [out addObject:[NSString stringWithFormat:@"%@=%@", key, value]];
    NSString *body = [out.count ? [out componentsJoinedByString:@"\n"] : @"" stringByAppendingString:@"\n"];
    return [body writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:NULL];
}
