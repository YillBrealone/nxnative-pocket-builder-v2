// The Touch Controls Layout Editor's shared model and in-game cards (DmGamepad.m).
//
// The editor is opened from the in-game menu ("Edit Touch Layout") on the Metal 4 (26.0) build and from the small Edit pill
// beside the layout button (or a long press on it) on the classic iOS 16.1 / 17.0 build. It lets the player
//   - resize every control, or one control on its own, from 40% to 400%,
//   - drag any control anywhere on the screen (2D and 3D layouts keep their own arrangement),
//   - fade the whole pad from 15% to 100%,
//   - edit A / B / X / Y on their own instead of the whole diamond ("Split ABXY"),
//   - add up to 12 custom macro buttons that press a combination of Switch buttons (Hold / Toggle / Turbo).
// Everything is saved in NSUserDefaults for the next start, one set per layout mode (2D, 3D).
//
// This header is shared by both compat front ends: the classic one (dm/ios/Sources/DmGamepad.m, iOS 16.1 / 17.0) and the
// Metal 4 one (the #else branch of the same file, iOS 26.0). It only uses UIKit and CoreGraphics, so nothing here depends on
// DmPadGeometry.h (which only the Metal 4 build has).
#pragma once

#import <UIKit/UIKit.h>

NS_ASSUME_NONNULL_BEGIN

// Every control the editor can move or resize, in one order both front ends share.
enum { DM_PAD_EDIT_FACE = 0, DM_PAD_EDIT_A, DM_PAD_EDIT_B, DM_PAD_EDIT_X, DM_PAD_EDIT_Y,
       DM_PAD_EDIT_STICK, DM_PAD_EDIT_DPAD, DM_PAD_EDIT_ZL, DM_PAD_EDIT_L, DM_PAD_EDIT_ZR, DM_PAD_EDIT_R,
       DM_PAD_EDIT_L3, DM_PAD_EDIT_R3, DM_PAD_EDIT_MINUS, DM_PAD_EDIT_PLUS, DM_PAD_EDIT_SWAP,
       DM_PAD_EDIT_RUN, DM_PAD_EDIT_AIM, DM_PAD_EDIT_THROW, DM_PAD_EDIT_GAS, DM_PAD_EDIT_BRAKE,
       DM_PAD_EDIT_N };
// The layouts that keep an arrangement of their own.
enum { DM_PAD_EDIT_SET_2D = 0, DM_PAD_EDIT_SET_3D, DM_PAD_EDIT_SET_N };
// What a macro button does while it is held.
enum { DM_PAD_MACRO_HOLD = 0, DM_PAD_MACRO_TOGGLE, DM_PAD_MACRO_TURBO };
enum { DM_PAD_MACRO_MAX = 12, DM_PAD_MACRO_LABEL_MAX = 16 };

static const CGFloat DM_PAD_SCALE_MIN = 0.4;        // 40%
static const CGFloat DM_PAD_SCALE_MAX = 4.0;        // 400%
static const CGFloat DM_PAD_OPACITY_MIN = 0.15;     // 15%
static const CGFloat DM_PAD_EDIT_SNAP = 0.035;      // the size slider snaps to 100% within this

// One control's saved edit: a free offset in points from its built-in place, and its own size factor (1 = the built-in size).
typedef struct { CGFloat dx, dy, scale; } DmPadEditItem;

// The names the editor shows, in the DM_PAD_EDIT_* order.
static inline NSString *_Nonnull dm_pad_edit_name(int c) {
    switch (c) {
        case DM_PAD_EDIT_FACE: return @"ABXY";
        case DM_PAD_EDIT_A: return @"Button A";
        case DM_PAD_EDIT_B: return @"Button B";
        case DM_PAD_EDIT_X: return @"Button X";
        case DM_PAD_EDIT_Y: return @"Button Y";
        case DM_PAD_EDIT_STICK: return @"Left Stick";
        case DM_PAD_EDIT_DPAD: return @"D-Pad";
        case DM_PAD_EDIT_ZL: return @"ZL";
        case DM_PAD_EDIT_L: return @"L";
        case DM_PAD_EDIT_ZR: return @"ZR";
        case DM_PAD_EDIT_R: return @"R";
        case DM_PAD_EDIT_L3: return @"L3";
        case DM_PAD_EDIT_R3: return @"R3";
        case DM_PAD_EDIT_MINUS: return @"Minus";
        case DM_PAD_EDIT_PLUS: return @"Plus";
        case DM_PAD_EDIT_SWAP: return @"Layout Button";
        case DM_PAD_EDIT_RUN: return @"Run";
        case DM_PAD_EDIT_AIM: return @"Aim";
        case DM_PAD_EDIT_THROW: return @"Throw";
        case DM_PAD_EDIT_GAS: return @"Gas";
        case DM_PAD_EDIT_BRAKE: return @"Brake";
        default: return @"";
    }
}

// The Switch button names a macro can combine, indexed by the front end's B_* order (A B X Y L3 R3 L R ZL ZR + - Up Down Left Right).
static NSString *const dm_pad_edit_btn_names[16] = {@"A", @"B", @"X", @"Y", @"L3", @"R3", @"L", @"R",
                                                             @"ZL", @"ZR", @"+", @"-", @"Up", @"Down", @"Left", @"Right"};

// "X+A" for a button mask, in the B_* order: the default label of a macro button.
static inline NSString *_Nonnull dm_pad_edit_default_label(uint64_t mask) {
    NSMutableArray<NSString *> *parts = [NSMutableArray array];
    for (int b = 0; b < 16; b++) if ((mask >> b) & 1ull) [parts addObject:dm_pad_edit_btn_names[b]];
    return parts.count ? [parts componentsJoinedByString:@"+"] : @"";
}

// One custom macro button: the buttons it presses, how it presses them, where it sits and how big it is.
@interface DmPadEditMacro : NSObject
@property (nonatomic) uint64_t mask;      // B_* bits
@property (nonatomic) int mode;           // DM_PAD_MACRO_HOLD / TOGGLE / TURBO
@property (nonatomic) CGFloat dx, dy;     // free offset in points from its slot's built-in place
@property (nonatomic) CGFloat scale;      // 1 = the built-in size
@property (nonatomic, copy) NSString *label;
- (instancetype)init;
- (NSString *)shownLabel;
@end

// The saved edits of one layout mode, read from and written to NSUserDefaults.
@interface DmPadEditState : NSObject
@property (nonatomic, readonly) NSString *scope;
@property (nonatomic) int set;            // DM_PAD_EDIT_SET_2D / _3D, which saved set is being edited
@property (nonatomic) CGFloat scale;      // the whole pad, 0.4..4
@property (nonatomic) CGFloat opacity;    // the whole pad, 0.15..1
@property (nonatomic) BOOL splitABXY;     // edit A / B / X / Y on their own

- (instancetype)initWithScope:(NSString *)scope;
- (void)selectSet:(int)set;               // loads that set's saved edits (saving the one being left)
- (void)reload;                           // drops unsaved edits: the saved ones of the selected set, as they were
- (void)save;

- (DmPadEditItem)itemFor:(int)c;
- (CGPoint)offsetFor:(int)c;
- (CGFloat)perControlScale:(int)c;        // the control's own factor (1 = untouched)
- (CGFloat)effectiveScale:(int)c;         // the whole pad's factor times the control's own, clamped to 40%..400%
- (void)setScale:(CGFloat)s forControl:(int)c;
- (void)moveControl:(int)c by:(CGPoint)d;
- (void)resetControl:(int)c;
- (void)resetAll:(BOOL)includeMacros;
- (BOOL)hasEdits;

- (NSArray<DmPadEditMacro *> *)macros;
- (void)addMacro:(DmPadEditMacro *)m;
- (void)removeMacroAtIndex:(NSUInteger)i;
- (void)moveMacroAtIndex:(NSUInteger)i by:(CGPoint)d;
- (void)setScale:(CGFloat)s forMacroAtIndex:(NSUInteger)i;
@end

// The card the cards call back into: whichever view holds them.
@protocol DmPadEditHost <NSObject>
- (void)padEditPlaceCard;                  // the card grew or was dragged: keep it inside the screen
- (void)padEditMacroCardLifted:(BOOL)lifted;   // the macro card's label field became first responder (the keyboard covers the screen)
@end

// The editor's card: size, opacity, Split ABXY, Reset Item / All / Everything, and the macro buttons.
@interface DmPadEditCard : UIView
@property (nonatomic, copy) void (^onSize)(CGFloat);
@property (nonatomic, copy) void (^onOpacity)(CGFloat);
@property (nonatomic, copy) void (^onApart)(BOOL);
@property (nonatomic, copy) void (^onSelectAll)(void);
@property (nonatomic, copy) void (^onResetItem)(void);
@property (nonatomic, copy) void (^onAddMacro)(void);
@property (nonatomic, copy) void (^onEditMacro)(void);
@property (nonatomic, copy) void (^onDeleteMacro)(void);
@property (nonatomic, copy) void (^onReset)(BOOL includeMacros);
@property (nonatomic, copy) void (^onCancel)(void);
@property (nonatomic, copy) void (^onDone)(void);
- (instancetype)initWithScale:(CGFloat)scale opacity:(CGFloat)opacity apart:(BOOL)apart min:(CGFloat)smin max:(CGFloat)smax opacityMin:(CGFloat)omin;
- (void)setSelectionName:(NSString *)name isMacro:(BOOL)isMacro hasSelection:(BOOL)hasSelection scale:(CGFloat)scale opacity:(CGFloat)opacity apart:(BOOL)apart macroCount:(int)macroCount;
- (CGSize)fittedSizeForWidth:(CGFloat)w;
- (CGFloat)minimumUsableWidth;
@end

// The macro button builder: a 4x4 Switch button picker (X + A and so on), Hold / Toggle / Turbo, an optional label.
@interface DmPadMacroCard : UIView
@property (nonatomic, copy) void (^onSave)(uint64_t mask, int mode, NSString *label);
@property (nonatomic, copy) void (^onDelete)(void);
@property (nonatomic, copy) void (^onCancel)(void);
- (instancetype)initWithMask:(uint64_t)mask mode:(int)mode label:(NSString *)label editing:(BOOL)editing;
- (CGSize)fittedSizeForWidth:(CGFloat)w maxHeight:(CGFloat)maxH;
- (CGFloat)minimumUsableWidth;
@end

// ---- DmPadEditMacro ----

@implementation DmPadEditMacro
- (instancetype)init {
    if ((self = [super init])) { _scale = 1; _mode = DM_PAD_MACRO_HOLD; _label = @""; }
    return self;
}
- (NSString *)shownLabel {
    NSString *t = [_label stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    return t.length ? t : dm_pad_edit_default_label(_mask);
}
@end

// ---- DmPadEditState ----

@implementation DmPadEditState {
    NSMutableArray<NSValue *> *_offsets;   // CGPoint, DM_PAD_EDIT_N
    NSMutableArray<NSNumber *> *_scales;   // CGFloat, DM_PAD_EDIT_N
    NSMutableArray<DmPadEditMacro *> *_macros;
    BOOL _loaded;
}

- (instancetype)initWithScope:(NSString *)scope {
    if ((self = [super init])) {
        _scope = [scope copy];
        _set = DM_PAD_EDIT_SET_2D;
        _scale = 1; _opacity = 1;
        _offsets = [NSMutableArray arrayWithCapacity:DM_PAD_EDIT_N];
        _scales = [NSMutableArray arrayWithCapacity:DM_PAD_EDIT_N];
        for (int i = 0; i < DM_PAD_EDIT_N; i++) { [_offsets addObject:[NSValue valueWithCGPoint:CGPointZero]]; [_scales addObject:@1]; }
        _macros = [NSMutableArray arrayWithCapacity:DM_PAD_MACRO_MAX];
        [self load];
    }
    return self;
}

- (NSString *)defaultsKey:(int)set { return [NSString stringWithFormat:@"%@.%d", _scope, set]; }

- (void)load {   // the saved edits of the selected layout mode, the built-in ones when nothing was saved
    _loaded = YES;
    _scale = 1; _opacity = 1; _splitABXY = NO;
    for (int i = 0; i < DM_PAD_EDIT_N; i++) { _offsets[i] = [NSValue valueWithCGPoint:CGPointZero]; [_scales replaceObjectAtIndex:i withObject:@1]; }
    NSDictionary *d = [NSUserDefaults.standardUserDefaults dictionaryForKey:[self defaultsKey:_set]];
    if (![d isKindOfClass:NSDictionary.class]) return;
    NSNumber *scale = d[@"scale"], *opacity = d[@"opacity"], *split = d[@"split"];
    if ([scale isKindOfClass:NSNumber.class]) _scale = fmax(DM_PAD_SCALE_MIN, fmin(DM_PAD_SCALE_MAX, scale.doubleValue));
    if ([opacity isKindOfClass:NSNumber.class]) _opacity = fmax(DM_PAD_OPACITY_MIN, fmin(1, opacity.doubleValue));
    if ([split isKindOfClass:NSNumber.class]) _splitABXY = split.boolValue;
    NSArray *items = d[@"items"];
    if ([items isKindOfClass:NSArray.class]) {
        for (NSUInteger i = 0; i < items.count && i < (NSUInteger)DM_PAD_EDIT_N; i++) {
            NSArray *v = items[i];
            if (![v isKindOfClass:NSArray.class] || v.count < 3) continue;
            _offsets[i] = [NSValue valueWithCGPoint:CGPointMake([v[0] doubleValue], [v[1] doubleValue])];
            [_scales replaceObjectAtIndex:i withObject:@(fmax(DM_PAD_SCALE_MIN, fmin(DM_PAD_SCALE_MAX, [v[2] doubleValue])))];
        }
    }
    NSArray *macros = d[@"macros"];
    if ([macros isKindOfClass:NSArray.class]) {
        for (NSDictionary *m in macros) {
            if (![m isKindOfClass:NSDictionary.class] || _macros.count >= DM_PAD_MACRO_MAX) break;
            DmPadEditMacro *macro = [DmPadEditMacro new];
            macro.mask = [m[@"mask"] unsignedLongLongValue] & 0xFFFFu;
            int mode = [m[@"mode"] intValue];
            macro.mode = mode >= DM_PAD_MACRO_HOLD && mode <= DM_PAD_MACRO_TURBO ? mode : DM_PAD_MACRO_HOLD;
            macro.dx = [m[@"dx"] doubleValue]; macro.dy = [m[@"dy"] doubleValue];
            CGFloat s = [m[@"scale"] doubleValue];
            macro.scale = s > 0 ? fmax(DM_PAD_SCALE_MIN, fmin(DM_PAD_SCALE_MAX, s)) : 1;
            NSString *label = m[@"label"];
            macro.label = [label isKindOfClass:NSString.class] ? label : @"";
            if (macro.mask) [_macros addObject:macro];
        }
    }
}

- (void)save {
    NSMutableArray *items = [NSMutableArray arrayWithCapacity:DM_PAD_EDIT_N];
    for (int i = 0; i < DM_PAD_EDIT_N; i++) {
        CGPoint o = _offsets[i].CGPointValue;
        [items addObject:@[@(o.x), @(o.y), _scales[i]]];
    }
    NSMutableArray *macros = [NSMutableArray arrayWithCapacity:_macros.count];
    for (DmPadEditMacro *m in _macros) {
        if (!m.mask) continue;
        [macros addObject:@{@"mask": @(m.mask), @"mode": @(m.mode), @"dx": @(m.dx), @"dy": @(m.dy),
                            @"scale": @(m.scale), @"label": m.label ?: @""}];
    }
    [NSUserDefaults.standardUserDefaults setObject:@{@"v": @1, @"scale": @(_scale), @"opacity": @(_opacity),
                                                     @"split": @(_splitABXY), @"items": items, @"macros": macros}
                                            forKey:[self defaultsKey:_set]];
}

- (void)selectSet:(int)set {
    if (set < 0 || set >= DM_PAD_EDIT_SET_N) return;
    if (_loaded) [self save];
    _set = set;
    [self reload];
}

- (void)reload {
    [_macros removeAllObjects];
    [self load];
}

- (DmPadEditItem)itemFor:(int)c {
    DmPadEditItem it = {0, 0, 1};
    if (c < 0 || c >= DM_PAD_EDIT_N) return it;
    CGPoint o = _offsets[c].CGPointValue;
    it.dx = o.x; it.dy = o.y; it.scale = _scales[c].doubleValue;
    return it;
}
- (CGPoint)offsetFor:(int)c {
    if (c < 0 || c >= DM_PAD_EDIT_N) return CGPointZero;
    return _offsets[c].CGPointValue;
}
- (CGFloat)perControlScale:(int)c { return (c < 0 || c >= DM_PAD_EDIT_N) ? 1 : _scales[c].doubleValue; }
- (CGFloat)effectiveScale:(int)c { return fmax(DM_PAD_SCALE_MIN, fmin(DM_PAD_SCALE_MAX, _scale * [self perControlScale:c])); }
- (void)setScale:(CGFloat)s forControl:(int)c {
    if (c < 0 || c >= DM_PAD_EDIT_N) return;
    CGFloat factor = fmax(DM_PAD_SCALE_MIN, fmin(DM_PAD_SCALE_MAX, s));
    [_scales replaceObjectAtIndex:c withObject:@(factor)];
}
- (void)moveControl:(int)c by:(CGPoint)d {
    if (c < 0 || c >= DM_PAD_EDIT_N) return;
    CGPoint o = _offsets[c].CGPointValue;
    _offsets[c] = [NSValue valueWithCGPoint:CGPointMake(o.x + d.x, o.y + d.y)];
}
- (void)resetControl:(int)c {
    if (c < 0 || c >= DM_PAD_EDIT_N) return;
    _offsets[c] = [NSValue valueWithCGPoint:CGPointZero];
    [_scales replaceObjectAtIndex:c withObject:@1];
    [self save];
}
- (void)resetAll:(BOOL)includeMacros {
    _scale = 1; _opacity = 1; _splitABXY = NO;
    for (int i = 0; i < DM_PAD_EDIT_N; i++) { _offsets[i] = [NSValue valueWithCGPoint:CGPointZero]; [_scales replaceObjectAtIndex:i withObject:@1]; }
    if (includeMacros) [_macros removeAllObjects];
    [self save];
}
- (BOOL)hasEdits {
    if (fabs(_scale - 1) > 0.001 || fabs(_opacity - 1) > 0.001 || _splitABXY) return YES;
    for (int i = 0; i < DM_PAD_EDIT_N; i++) {
        CGPoint o = _offsets[i].CGPointValue;
        if (fabs(o.x) > 0.5 || fabs(o.y) > 0.5 || fabs(_scales[i].doubleValue - 1) > 0.001) return YES;
    }
    return _macros.count > 0;
}

- (NSArray<DmPadEditMacro *> *)macros { return _macros; }
- (void)addMacro:(DmPadEditMacro *)m {
    if (!m || !m.mask || _macros.count >= DM_PAD_MACRO_MAX) return;
    [_macros addObject:m];
    [self save];
}
- (void)removeMacroAtIndex:(NSUInteger)i {
    if (i >= _macros.count) return;
    [_macros removeObjectAtIndex:i];
    [self save];
}
- (void)moveMacroAtIndex:(NSUInteger)i by:(CGPoint)d {
    if (i >= _macros.count) return;
    DmPadEditMacro *m = _macros[i];
    m.dx += d.x; m.dy += d.y;
}
- (void)setScale:(CGFloat)s forMacroAtIndex:(NSUInteger)i {
    if (i >= _macros.count) return;
    _macros[i].scale = fmax(DM_PAD_SCALE_MIN, fmin(DM_PAD_SCALE_MAX, s));
}
@end

// ---- The cards' shared helpers ----

static UILabel *dm_edit_label(NSString *text, CGFloat size, UIFontWeight weight, CGFloat alpha) {
    UILabel *l = [UILabel new];
    l.text = text; l.font = [UIFont systemFontOfSize:size weight:weight];
    l.textColor = [UIColor colorWithWhite:1 alpha:alpha];
    return l;
}
// Every button on the cards keeps its title on one line: a raised text size (or a narrow screen) must not turn "Cancel"
// into a column of single letters. The font follows the text size setting only up to +3pt (the cards are fixed panels), the
// title label is held to one line, and the button resists being squeezed below it, so the row's spacer closes up first.
static UIFont *dm_edit_capped_font(CGFloat size, UIFontWeight weight) {
    UIFont *base = [UIFont systemFontOfSize:size weight:weight];
    return [[UIFontMetrics metricsForTextStyle:UIFontTextStyleSubheadline] scaledFontForFont:base maximumPointSize:size + 3];
}
static UIButtonConfiguration *dm_edit_flat_title(UIButtonConfiguration *c, CGFloat size) {
    c.titleTextAttributesTransformer = ^NSDictionary<NSAttributedStringKey, id> *(NSDictionary<NSAttributedStringKey, id> *attrs) {
        NSMutableDictionary<NSAttributedStringKey, id> *out = [attrs mutableCopy];
        out[NSFontAttributeName] = dm_edit_capped_font(size, UIFontWeightSemibold);
        return out;
    };
    return c;
}
static void dm_edit_one_line(UIButton *b) {
    b.titleLabel.numberOfLines = 1; b.titleLabel.lineBreakMode = NSLineBreakByTruncatingTail;
    b.titleLabel.adjustsFontSizeToFitWidth = YES; b.titleLabel.minimumScaleFactor = 0.75;
    [b setContentCompressionResistancePriority:UILayoutPriorityRequired - 1 forAxis:UILayoutConstraintAxisHorizontal];
    [b setContentHuggingPriority:UILayoutPriorityDefaultHigh forAxis:UILayoutConstraintAxisHorizontal];
    [b.heightAnchor constraintGreaterThanOrEqualToConstant:30].active = YES;
    b.configurationUpdateHandler = ^(UIButton *btn) {   // a new title or state rebuilds the label: hold it to the one line
        btn.titleLabel.numberOfLines = 1; btn.titleLabel.lineBreakMode = NSLineBreakByTruncatingTail;
        btn.titleLabel.adjustsFontSizeToFitWidth = YES; btn.titleLabel.minimumScaleFactor = 0.75;
    };
}
static UILabel *dm_edit_flat_label(UILabel *l) {
    l.numberOfLines = 1; l.lineBreakMode = NSLineBreakByTruncatingTail;
    l.adjustsFontSizeToFitWidth = YES; l.minimumScaleFactor = 0.8;
    return l;
}
static CGFloat dm_edit_rows_width(NSArray<UIView *> *rows) {   // the widest row at its natural size
    CGFloat w = 0;
    for (UIView *r in rows) {
        if (r.hidden) continue;
        w = fmax(w, ceil([r systemLayoutSizeFittingSize:UILayoutFittingCompressedSize].width));
    }
    return w;
}
static UIColor *dm_edit_accent(void) { return [UIColor colorWithRed:0.35 green:0.82 blue:1.0 alpha:1]; }
static UIColor *dm_edit_danger(void) { return [UIColor colorWithRed:1.0 green:0.45 blue:0.4 alpha:1]; }
static void dm_edit_card_skin(UIView *v, CGFloat alpha) {
    v.overrideUserInterfaceStyle = UIUserInterfaceStyleDark;
    v.backgroundColor = [UIColor colorWithRed:0.09 green:0.09 blue:0.11 alpha:alpha];
    v.layer.cornerRadius = 20;
    v.layer.borderWidth = 1; v.layer.borderColor = [UIColor colorWithWhite:1 alpha:0.18].CGColor;
    v.layer.shadowColor = UIColor.blackColor.CGColor; v.layer.shadowOpacity = 0.45;
    v.layer.shadowRadius = 14; v.layer.shadowOffset = CGSizeMake(0, 4);
}

// ---- DmPadEditCard ----

@implementation DmPadEditCard {
    UISlider *_size, *_opacity;
    UILabel *_badge, *_subtitle, *_sizeName, *_sizeValue, *_opacityValue, *_contextHint;
    UISwitch *_apart;
    UIButton *_allBtn, *_collapseBtn, *_resetItemBtn, *_editMacroBtn, *_deleteMacroBtn, *_addMacroBtn, *_doneCompactBtn;
    UIStackView *_bodyStack;
    NSArray<UIView *> *_widthRows;   // the rows that must stay on one line
    CGFloat _minWidth;
    BOOL _collapsed, _hasSelection, _wasMacro, _wasFull;
}

- (UIStackView *)rowNamed:(UILabel *)nameLabel slider:(UISlider *)slider value:(UILabel *)value {
    [nameLabel.widthAnchor constraintEqualToConstant:58].active = YES;
    dm_edit_flat_label(nameLabel);
    value.font = [UIFont monospacedDigitSystemFontOfSize:13 weight:UIFontWeightMedium]; value.textAlignment = NSTextAlignmentRight;
    dm_edit_flat_label(value);
    [value.widthAnchor constraintEqualToConstant:48].active = YES;
    UIStackView *r = [[UIStackView alloc] initWithArrangedSubviews:@[nameLabel, slider, value]];
    r.axis = UILayoutConstraintAxisHorizontal; r.spacing = 8; r.alignment = UIStackViewAlignmentCenter;
    return r;
}

- (UIButton *)button:(NSString *)title style:(int)style tint:(UIColor *)tint action:(void (^)(void))block {
    UIButtonConfiguration *c = style == 2 ? [UIButtonConfiguration filledButtonConfiguration]
        : style == 1 ? [UIButtonConfiguration tintedButtonConfiguration] : [UIButtonConfiguration plainButtonConfiguration];
    c.title = title; c.buttonSize = UIButtonConfigurationSizeSmall; c.cornerStyle = UIButtonConfigurationCornerStyleCapsule;
    c.contentInsets = NSDirectionalEdgeInsetsMake(5, 11, 5, 11);
    c = dm_edit_flat_title(c, 13);
    if (tint) {
        c.baseForegroundColor = tint;
        if (style == 1 || style == 2) c.baseBackgroundColor = tint;
    } else if (style == 0) {
        c.baseForegroundColor = dm_edit_danger();
    }
    UIButton *b = [UIButton buttonWithConfiguration:c primaryAction:[UIAction actionWithHandler:^(UIAction *a) { (void)a; if (block) block(); }]];
    dm_edit_one_line(b);
    return b;
}

- (instancetype)initWithScale:(CGFloat)scale opacity:(CGFloat)opacity apart:(BOOL)apart min:(CGFloat)smin max:(CGFloat)smax opacityMin:(CGFloat)omin {
    if ((self = [super initWithFrame:CGRectZero])) {
        dm_edit_card_skin(self, 0.96);
        __weak DmPadEditCard *weak = self;
        UIColor *cyan = dm_edit_accent(), *danger = dm_edit_danger();

        UILabel *title = dm_edit_label(@"Edit Layout", 15, UIFontWeightBold, 1);
        [title setContentHuggingPriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];
        _badge = dm_edit_label(@"All Controls", 11, UIFontWeightSemibold, 0.95);
        _badge.textColor = cyan; _badge.textAlignment = NSTextAlignmentCenter; _badge.numberOfLines = 1;
        _badge.backgroundColor = [cyan colorWithAlphaComponent:0.16];
        _badge.layer.cornerRadius = 9; _badge.layer.masksToBounds = YES;
        [_badge setContentCompressionResistancePriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
        UIView *badgeWrap = [UIView new]; _badge.translatesAutoresizingMaskIntoConstraints = NO; [badgeWrap addSubview:_badge];
        [NSLayoutConstraint activateConstraints:@[
            [_badge.topAnchor constraintEqualToAnchor:badgeWrap.topAnchor], [_badge.bottomAnchor constraintEqualToAnchor:badgeWrap.bottomAnchor],
            [_badge.leadingAnchor constraintEqualToAnchor:badgeWrap.leadingAnchor], [_badge.trailingAnchor constraintEqualToAnchor:badgeWrap.trailingAnchor],
            [_badge.heightAnchor constraintEqualToConstant:20], [_badge.widthAnchor constraintGreaterThanOrEqualToConstant:72],
        ]];

        UIView *topSpacer = [UIView new]; [topSpacer setContentHuggingPriority:UILayoutPriorityDefaultLow - 1 forAxis:UILayoutConstraintAxisHorizontal];
        _allBtn = [self button:@"All" style:1 tint:cyan action:^{ if (weak.onSelectAll) weak.onSelectAll(); }];
        _allBtn.hidden = YES;
        _doneCompactBtn = [self button:@"Done" style:2 tint:nil action:^{ if (weak.onDone) weak.onDone(); }];
        _doneCompactBtn.hidden = YES;
        _collapseBtn = [self button:@"Hide" style:1 tint:[UIColor colorWithWhite:0.9 alpha:1] action:^{ [weak toggleCollapse]; }];

        UIStackView *titleRow = [[UIStackView alloc] initWithArrangedSubviews:@[title, badgeWrap, topSpacer, _allBtn, _doneCompactBtn, _collapseBtn]];
        titleRow.axis = UILayoutConstraintAxisHorizontal; titleRow.spacing = 6; titleRow.alignment = UIStackViewAlignmentCenter;
        _subtitle = dm_edit_label(@"Tap a control to resize it (up to 400%) - drag it to move - drag this bar to move the card", 11, UIFontWeightRegular, 0.58);
        _subtitle.numberOfLines = 0;
        UIStackView *head = [[UIStackView alloc] initWithArrangedSubviews:@[titleRow, _subtitle]];
        head.axis = UILayoutConstraintAxisVertical; head.spacing = 3;
        UIView *grip = [UIView new]; head.translatesAutoresizingMaskIntoConstraints = NO; [grip addSubview:head];
        [NSLayoutConstraint activateConstraints:@[
            [head.topAnchor constraintEqualToAnchor:grip.topAnchor], [head.bottomAnchor constraintEqualToAnchor:grip.bottomAnchor],
            [head.leadingAnchor constraintEqualToAnchor:grip.leadingAnchor], [head.trailingAnchor constraintEqualToAnchor:grip.trailingAnchor],
        ]];
        [grip addGestureRecognizer:[[UIPanGestureRecognizer alloc] initWithTarget:self action:@selector(pan:)]];

        _sizeName = dm_edit_label(@"All Size", 13, UIFontWeightMedium, 0.88);
        _size = [UISlider new]; _size.minimumValue = smin; _size.maximumValue = smax; _size.value = scale;
        _size.minimumTrackTintColor = cyan;
        _sizeValue = dm_edit_label(@"", 13, UIFontWeightMedium, 0.92);
        _sizeValue.userInteractionEnabled = YES;
        [_sizeValue addGestureRecognizer:[[UITapGestureRecognizer alloc] initWithTarget:self action:@selector(sizeValueTapped)]];
        [_size addTarget:self action:@selector(sizeChanged) forControlEvents:UIControlEventValueChanged];

        _opacity = [UISlider new]; _opacity.minimumValue = omin; _opacity.maximumValue = 1; _opacity.value = opacity;
        _opacityValue = dm_edit_label(@"", 13, UIFontWeightMedium, 0.85);
        [_opacity addTarget:self action:@selector(opacityChanged) forControlEvents:UIControlEventValueChanged];

        UILabel *apartName = dm_edit_flat_label(dm_edit_label(@"Split ABXY", 12, UIFontWeightMedium, 0.85));
        [apartName setContentHuggingPriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];
        _apart = [UISwitch new]; _apart.on = apart; _apart.transform = CGAffineTransformMakeScale(0.82, 0.82);
        [_apart addTarget:self action:@selector(apartChanged) forControlEvents:UIControlEventValueChanged];
        [_apart setContentHuggingPriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];

        UIView *midSpacer = [UIView new]; [midSpacer setContentHuggingPriority:UILayoutPriorityDefaultLow - 1 forAxis:UILayoutConstraintAxisHorizontal];
        _contextHint = dm_edit_flat_label(dm_edit_label(@"Tap a button to edit it", 11, UIFontWeightRegular, 0.5));
        _contextHint.textAlignment = NSTextAlignmentRight;
        [_contextHint setContentCompressionResistancePriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
        _resetItemBtn = [self button:@"Reset Item" style:1 tint:danger action:^{ if (weak.onResetItem) weak.onResetItem(); }];
        _resetItemBtn.hidden = YES;
        _editMacroBtn = [self button:@"Edit" style:1 tint:cyan action:^{ if (weak.onEditMacro) weak.onEditMacro(); }];
        _editMacroBtn.hidden = YES;
        _deleteMacroBtn = [self button:@"Delete" style:0 tint:danger action:^{ if (weak.onDeleteMacro) weak.onDeleteMacro(); }];
        _deleteMacroBtn.hidden = YES;

        UIStackView *contextRow = [[UIStackView alloc] initWithArrangedSubviews:@[apartName, _apart, midSpacer, _contextHint, _resetItemBtn, _editMacroBtn, _deleteMacroBtn]];
        contextRow.axis = UILayoutConstraintAxisHorizontal; contextRow.spacing = 6; contextRow.alignment = UIStackViewAlignmentCenter;

        _addMacroBtn = [self button:@"+ Macro" style:1 tint:cyan action:^{ if (weak.onAddMacro) weak.onAddMacro(); }];
        UIButtonConfiguration *rcfg = [UIButtonConfiguration plainButtonConfiguration];
        rcfg.title = @"Reset"; rcfg.buttonSize = UIButtonConfigurationSizeSmall; rcfg.cornerStyle = UIButtonConfigurationCornerStyleCapsule;
        rcfg.contentInsets = NSDirectionalEdgeInsetsMake(5, 11, 5, 11);
        rcfg = dm_edit_flat_title(rcfg, 13);
        rcfg.baseForegroundColor = danger;
        UIButton *resetBtn = [UIButton buttonWithConfiguration:rcfg primaryAction:nil];
        dm_edit_one_line(resetBtn);
        resetBtn.showsMenuAsPrimaryAction = YES;
        UIAction *resetLayoutAct = [UIAction actionWithTitle:@"Reset Positions & Sizes" image:[UIImage systemImageNamed:@"arrow.counterclockwise"] identifier:nil handler:^(UIAction *a) { (void)a; if (weak.onReset) weak.onReset(NO); }];
        UIAction *resetAllAct = [UIAction actionWithTitle:@"Reset Everything (incl. Macros)" image:[UIImage systemImageNamed:@"trash"] identifier:nil handler:^(UIAction *a) { (void)a; if (weak.onReset) weak.onReset(YES); }];
        resetAllAct.attributes = UIMenuElementAttributesDestructive;
        resetBtn.menu = [UIMenu menuWithTitle:@"" children:@[resetLayoutAct, resetAllAct]];

        UIView *botSpacer = [UIView new]; [botSpacer setContentHuggingPriority:UILayoutPriorityDefaultLow - 1 forAxis:UILayoutConstraintAxisHorizontal];
        UIStackView *buttons = [[UIStackView alloc] initWithArrangedSubviews:@[
            _addMacroBtn, resetBtn, botSpacer,
            [self button:@"Cancel" style:1 tint:nil action:^{ if (weak.onCancel) weak.onCancel(); }],
            [self button:@"Done" style:2 tint:nil action:^{ if (weak.onDone) weak.onDone(); }],
        ]];
        buttons.axis = UILayoutConstraintAxisHorizontal; buttons.spacing = 6; buttons.alignment = UIStackViewAlignmentCenter;
        _widthRows = @[titleRow, contextRow, buttons];

        _bodyStack = [[UIStackView alloc] initWithArrangedSubviews:@[
            [self rowNamed:_sizeName slider:_size value:_sizeValue],
            [self rowNamed:dm_edit_label(@"Opacity", 13, UIFontWeightMedium, 0.85) slider:_opacity value:_opacityValue],
            contextRow,
            buttons,
        ]];
        _bodyStack.axis = UILayoutConstraintAxisVertical; _bodyStack.spacing = 8;

        UIStackView *all = [[UIStackView alloc] initWithArrangedSubviews:@[grip, _bodyStack]];
        all.axis = UILayoutConstraintAxisVertical; all.spacing = 8; all.translatesAutoresizingMaskIntoConstraints = NO; [self addSubview:all];
        [NSLayoutConstraint activateConstraints:@[
            [all.topAnchor constraintEqualToAnchor:self.topAnchor constant:12], [all.bottomAnchor constraintEqualToAnchor:self.bottomAnchor constant:-10],
            [all.leadingAnchor constraintEqualToAnchor:self.leadingAnchor constant:14], [all.trailingAnchor constraintEqualToAnchor:self.trailingAnchor constant:-14],
        ]];
        [self showValues];
    }
    return self;
}

- (void)toggleCollapse {
    _collapsed = !_collapsed;
    _minWidth = 0;
    _bodyStack.hidden = _collapsed;
    _subtitle.hidden = _collapsed;
    _doneCompactBtn.hidden = !_collapsed;
    _allBtn.hidden = _collapsed || !_hasSelection;
    UIButtonConfiguration *c = _collapseBtn.configuration;
    c.title = _collapsed ? @"Show" : @"Hide";
    _collapseBtn.configuration = c;
    if ([self.superview respondsToSelector:@selector(padEditPlaceCard)]) [(id)self.superview padEditPlaceCard];
}
- (void)showValues {
    _sizeValue.text = [NSString stringWithFormat:@"%d%%", (int)lround(_size.value * 100)];
    _opacityValue.text = [NSString stringWithFormat:@"%d%%", (int)lround(_opacity.value * 100)];
}
- (void)setSelectionName:(NSString *)name isMacro:(BOOL)isMacro hasSelection:(BOOL)hasSelection scale:(CGFloat)scale opacity:(CGFloat)opacity apart:(BOOL)apart macroCount:(int)macroCount {
    _hasSelection = hasSelection;
    NSString *badge = [NSString stringWithFormat:@"  %@  ", name.length ? name : @"All Controls"];
    BOOL full = macroCount >= DM_PAD_MACRO_MAX;
    if (![badge isEqualToString:_badge.text] || isMacro != _wasMacro || full != _wasFull) _minWidth = 0;   // the words changed: measure again
    _wasMacro = isMacro; _wasFull = full;
    _badge.text = badge;
    _sizeName.text = hasSelection ? @"Size" : @"All Size";
    _size.value = (float)fmax(_size.minimumValue, fmin(_size.maximumValue, scale));
    _opacity.value = (float)fmax(_opacity.minimumValue, fmin(_opacity.maximumValue, opacity));
    if (_apart.isOn != apart) _apart.on = apart;
    _allBtn.hidden = _collapsed || !hasSelection;
    _contextHint.hidden = hasSelection;
    _resetItemBtn.hidden = !hasSelection || isMacro;
    _editMacroBtn.hidden = !isMacro;
    _deleteMacroBtn.hidden = !isMacro;
    _addMacroBtn.enabled = !full;
    UIButtonConfiguration *ac = _addMacroBtn.configuration;
    ac.title = full ? @"Max 12" : @"+ Macro";
    _addMacroBtn.configuration = ac;
    [self showValues];
}
- (void)sizeValueTapped {
    _size.value = 1;
    [self showValues]; if (self.onSize) self.onSize(1);
}
- (void)sizeChanged {
    if (fabs(_size.value - 1) < DM_PAD_EDIT_SNAP) _size.value = 1;   // a gentle snap to 100% across 40%..400%
    [self showValues]; if (self.onSize) self.onSize(_size.value);
}
- (void)opacityChanged {
    if (_opacity.value > 0.975) _opacity.value = 1;
    [self showValues]; if (self.onOpacity) self.onOpacity(_opacity.value);
}
- (void)apartChanged { if (self.onApart) self.onApart(_apart.isOn); }
- (void)pan:(UIPanGestureRecognizer *)g {
    UIView *sv = self.superview; if (!sv) return;
    CGPoint t = [g translationInView:sv];
    self.center = CGPointMake(self.center.x + t.x, self.center.y + t.y);
    [g setTranslation:CGPointZero inView:sv];
    if ([sv respondsToSelector:@selector(padEditPlaceCard)]) [(id)sv padEditPlaceCard];
}
- (CGSize)fittedSizeForWidth:(CGFloat)w {
    CGSize s = [self systemLayoutSizeFittingSize:CGSizeMake(w, UILayoutFittingCompressedSize.height) withHorizontalFittingPriority:UILayoutPriorityRequired verticalFittingPriority:UILayoutPriorityFittingSizeLevel];
    return CGSizeMake(w, ceil(s.height));
}
- (CGFloat)minimumUsableWidth {
    if (_minWidth <= 0) {
        NSArray<UIView *> *rows = (_collapsed && _widthRows.count) ? @[_widthRows.firstObject] : _widthRows;
        _minWidth = dm_edit_rows_width(rows) + 28;
    }
    return _minWidth;
}
// Swallow stray touches on the card's background so they never leak through to the controls underneath.
- (void)touchesBegan:(NSSet<UITouch *> *)ts withEvent:(nullable UIEvent *)e { (void)ts; (void)e; }
- (void)touchesMoved:(NSSet<UITouch *> *)ts withEvent:(nullable UIEvent *)e { (void)ts; (void)e; }
- (void)touchesEnded:(NSSet<UITouch *> *)ts withEvent:(nullable UIEvent *)e { (void)ts; (void)e; }
- (void)touchesCancelled:(NSSet<UITouch *> *)ts withEvent:(nullable UIEvent *)e { (void)ts; (void)e; }
@end

// ---- DmPadMacroCard ----

@implementation DmPadMacroCard {
    uint64_t _mask;
    int _order[16]; int _orderLen;
    UIButton *_gridBtn[16];
    UISegmentedControl *_modeSeg;
    UITextField *_labelField;
    UILabel *_previewBadge;
    UIButton *_saveBtn;
    UIScrollView *_scroll;
    UIStackView *_content;
    NSArray<UIView *> *_widthRows;
    CGFloat _minWidth;
}
static const struct { int bit; const char *title; } k_macro_grid[16] = {
    {0, "A"}, {1, "B"}, {2, "X"}, {3, "Y"},
    {6, "L"}, {8, "ZL"}, {7, "R"}, {9, "ZR"},
    {4, "L3"}, {5, "R3"}, {11, "-"}, {10, "+"},
    {13, "Down"}, {12, "Up"}, {15, "Right"}, {14, "Left"},
};
static UIColor *dm_macro_mode_accent(int mode) {
    if (mode == DM_PAD_MACRO_TOGGLE) return [UIColor colorWithRed:1.0 green:0.78 blue:0.32 alpha:1];
    if (mode == DM_PAD_MACRO_TURBO) return [UIColor colorWithRed:0.38 green:0.92 blue:0.62 alpha:1];
    return dm_edit_accent();
}
- (instancetype)initWithMask:(uint64_t)mask mode:(int)mode label:(NSString *)existingLabel editing:(BOOL)editing {
    if ((self = [super initWithFrame:CGRectZero])) {
        _mask = mask & 0xFFFFu;
        dm_edit_card_skin(self, 0.97);
        __weak DmPadMacroCard *weak = self;

        UILabel *title = dm_edit_label(editing ? @"Edit Macro Button" : @"New Macro Button", 15, UIFontWeightBold, 1);
        _previewBadge = dm_edit_label(@"Pick buttons", 12, UIFontWeightBold, 1);
        _previewBadge.textAlignment = NSTextAlignmentCenter; _previewBadge.numberOfLines = 1;
        _previewBadge.layer.cornerRadius = 11; _previewBadge.layer.masksToBounds = YES; _previewBadge.layer.borderWidth = 1;
        [_previewBadge.heightAnchor constraintEqualToConstant:24].active = YES;
        [_previewBadge.widthAnchor constraintGreaterThanOrEqualToConstant:76].active = YES;
        UIView *hSpacer = [UIView new]; [hSpacer setContentHuggingPriority:UILayoutPriorityDefaultLow - 1 forAxis:UILayoutConstraintAxisHorizontal];
        UIStackView *header = [[UIStackView alloc] initWithArrangedSubviews:@[title, hSpacer, _previewBadge]];
        header.axis = UILayoutConstraintAxisHorizontal; header.spacing = 8; header.alignment = UIStackViewAlignmentCenter;

        // 4x4 Switch button picker: tap any buttons (X + A and so on) to combine them into one.
        NSMutableArray<UIView *> *rows = [NSMutableArray arrayWithCapacity:4];
        for (int r = 0; r < 4; r++) {
            NSMutableArray<UIView *> *cols = [NSMutableArray arrayWithCapacity:4];
            for (int c = 0; c < 4; c++) {
                int idx = r * 4 + c, bit = k_macro_grid[idx].bit;
                UIButtonConfiguration *cfg = [UIButtonConfiguration tintedButtonConfiguration];
                cfg.title = @(k_macro_grid[idx].title);
                cfg.buttonSize = UIButtonConfigurationSizeSmall;
                cfg.cornerStyle = UIButtonConfigurationCornerStyleCapsule;
                cfg = dm_edit_flat_title(cfg, 13);
                UIButton *b = [UIButton buttonWithConfiguration:cfg primaryAction:[UIAction actionWithHandler:^(UIAction *a) {
                    (void)a; [weak toggleBit:bit];
                }]];
                dm_edit_one_line(b);
                [b.heightAnchor constraintEqualToConstant:30].active = YES;
                _gridBtn[idx] = b;
                [cols addObject:b];
            }
            UIStackView *row = [[UIStackView alloc] initWithArrangedSubviews:cols];
            row.axis = UILayoutConstraintAxisHorizontal; row.spacing = 6; row.distribution = UIStackViewDistributionFillEqually;
            [rows addObject:row];
        }
        UIStackView *grid = [[UIStackView alloc] initWithArrangedSubviews:rows];
        grid.axis = UILayoutConstraintAxisVertical; grid.spacing = 5;

        _modeSeg = [[UISegmentedControl alloc] initWithItems:@[@"Hold", @"Toggle", @"Turbo"]];
        [_modeSeg setTitleTextAttributes:@{NSFontAttributeName: dm_edit_capped_font(13, UIFontWeightMedium)} forState:UIControlStateNormal];
        [_modeSeg setTitleTextAttributes:@{NSFontAttributeName: dm_edit_capped_font(13, UIFontWeightSemibold)} forState:UIControlStateSelected];
        _modeSeg.selectedSegmentIndex = (mode >= DM_PAD_MACRO_HOLD && mode <= DM_PAD_MACRO_TURBO) ? mode : DM_PAD_MACRO_HOLD;
        [_modeSeg addTarget:self action:@selector(refreshState) forControlEvents:UIControlEventValueChanged];
        [_modeSeg.heightAnchor constraintEqualToConstant:30].active = YES;

        _labelField = [UITextField new];
        _labelField.placeholder = @"Auto label";
        _labelField.font = [UIFont systemFontOfSize:13 weight:UIFontWeightMedium];
        _labelField.textColor = UIColor.whiteColor;
        _labelField.backgroundColor = [UIColor colorWithWhite:1 alpha:0.1];
        _labelField.layer.cornerRadius = 8; _labelField.layer.borderWidth = 1; _labelField.layer.borderColor = [UIColor colorWithWhite:1 alpha:0.18].CGColor;
        _labelField.leftView = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 8, 1)]; _labelField.leftViewMode = UITextFieldViewModeAlways;
        _labelField.rightView = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 8, 1)]; _labelField.rightViewMode = UITextFieldViewModeAlways;
        _labelField.autocorrectionType = UITextAutocorrectionTypeNo; _labelField.autocapitalizationType = UITextAutocapitalizationTypeAllCharacters;
        _labelField.returnKeyType = UIReturnKeyDone; _labelField.clearButtonMode = UITextFieldViewModeWhileEditing;
        [_labelField.heightAnchor constraintEqualToConstant:30].active = YES;
        [_labelField.widthAnchor constraintEqualToConstant:112].active = YES;
        [_labelField addTarget:self action:@selector(refreshState) forControlEvents:UIControlEventEditingChanged];
        [_labelField addTarget:self action:@selector(fieldBegan) forControlEvents:UIControlEventEditingDidBegin];
        [_labelField addTarget:self action:@selector(fieldEnded) forControlEvents:UIControlEventEditingDidEnd];
        [_labelField addTarget:self action:@selector(fieldReturn) forControlEvents:UIControlEventEditingDidEndOnExit];
        if (editing && existingLabel.length && ![existingLabel isEqualToString:dm_pad_edit_default_label(_mask)]) _labelField.text = existingLabel;
        UIStackView *modeRow = [[UIStackView alloc] initWithArrangedSubviews:@[_modeSeg, _labelField]];
        modeRow.axis = UILayoutConstraintAxisHorizontal; modeRow.spacing = 8; modeRow.alignment = UIStackViewAlignmentCenter;

        UIButtonConfiguration *clrCfg = [UIButtonConfiguration plainButtonConfiguration];
        clrCfg.title = @"Clear"; clrCfg.buttonSize = UIButtonConfigurationSizeSmall; clrCfg.cornerStyle = UIButtonConfigurationCornerStyleCapsule;
        clrCfg.contentInsets = NSDirectionalEdgeInsetsMake(5, 11, 5, 11);
        clrCfg = dm_edit_flat_title(clrCfg, 13);
        clrCfg.baseForegroundColor = [UIColor colorWithWhite:0.72 alpha:1];
        UIButton *clearBtn = [UIButton buttonWithConfiguration:clrCfg primaryAction:[UIAction actionWithHandler:^(UIAction *a) {
            (void)a; [weak clearBits];
        }]];
        dm_edit_one_line(clearBtn);

        NSMutableArray<UIView *> *actViews = [NSMutableArray arrayWithObject:clearBtn];
        if (editing) {
            UIButtonConfiguration *delCfg = [UIButtonConfiguration plainButtonConfiguration];
            delCfg.title = @"Delete"; delCfg.buttonSize = UIButtonConfigurationSizeSmall; delCfg.cornerStyle = UIButtonConfigurationCornerStyleCapsule;
            delCfg.contentInsets = NSDirectionalEdgeInsetsMake(5, 11, 5, 11);
            delCfg = dm_edit_flat_title(delCfg, 13);
            delCfg.baseForegroundColor = dm_edit_danger();
            UIButton *delBtn = [UIButton buttonWithConfiguration:delCfg primaryAction:[UIAction actionWithHandler:^(UIAction *a) {
                (void)a; [weak endEditing:YES]; if (weak.onDelete) weak.onDelete();
            }]];
            dm_edit_one_line(delBtn);
            [actViews addObject:delBtn];
        }
        UIView *bSpacer = [UIView new]; [bSpacer setContentHuggingPriority:UILayoutPriorityDefaultLow - 1 forAxis:UILayoutConstraintAxisHorizontal];
        [actViews addObject:bSpacer];

        UIButtonConfiguration *canCfg = [UIButtonConfiguration tintedButtonConfiguration];
        canCfg.title = @"Cancel"; canCfg.buttonSize = UIButtonConfigurationSizeSmall; canCfg.cornerStyle = UIButtonConfigurationCornerStyleCapsule;
        canCfg.contentInsets = NSDirectionalEdgeInsetsMake(5, 11, 5, 11);
        canCfg = dm_edit_flat_title(canCfg, 13);
        UIButton *canBtn = [UIButton buttonWithConfiguration:canCfg primaryAction:[UIAction actionWithHandler:^(UIAction *a) {
            (void)a; [weak endEditing:YES]; if (weak.onCancel) weak.onCancel();
        }]];
        dm_edit_one_line(canBtn);
        [actViews addObject:canBtn];

        UIButtonConfiguration *savCfg = [UIButtonConfiguration filledButtonConfiguration];
        savCfg.title = editing ? @"Save" : @"Add"; savCfg.buttonSize = UIButtonConfigurationSizeSmall; savCfg.cornerStyle = UIButtonConfigurationCornerStyleCapsule;
        savCfg.contentInsets = NSDirectionalEdgeInsetsMake(5, 11, 5, 11);
        savCfg = dm_edit_flat_title(savCfg, 13);
        _saveBtn = [UIButton buttonWithConfiguration:savCfg primaryAction:[UIAction actionWithHandler:^(UIAction *a) {
            (void)a; [weak commitSave];
        }]];
        dm_edit_one_line(_saveBtn);
        [actViews addObject:_saveBtn];
        UIStackView *actions = [[UIStackView alloc] initWithArrangedSubviews:actViews];
        actions.axis = UILayoutConstraintAxisHorizontal; actions.spacing = 6; actions.alignment = UIStackViewAlignmentCenter;
        _widthRows = @[header, modeRow, actions];

        _content = [[UIStackView alloc] initWithArrangedSubviews:@[header, grid, modeRow, actions]];
        _content.axis = UILayoutConstraintAxisVertical; _content.spacing = 8; _content.translatesAutoresizingMaskIntoConstraints = NO;

        _scroll = [UIScrollView new]; _scroll.translatesAutoresizingMaskIntoConstraints = NO;
        _scroll.showsVerticalScrollIndicator = YES; _scroll.alwaysBounceVertical = NO;
        [_scroll addSubview:_content]; [self addSubview:_scroll];
        [NSLayoutConstraint activateConstraints:@[
            [_scroll.topAnchor constraintEqualToAnchor:self.topAnchor constant:12], [_scroll.bottomAnchor constraintEqualToAnchor:self.bottomAnchor constant:-12],
            [_scroll.leadingAnchor constraintEqualToAnchor:self.leadingAnchor constant:14], [_scroll.trailingAnchor constraintEqualToAnchor:self.trailingAnchor constant:-14],
            [_content.topAnchor constraintEqualToAnchor:_scroll.contentLayoutGuide.topAnchor], [_content.bottomAnchor constraintEqualToAnchor:_scroll.contentLayoutGuide.bottomAnchor],
            [_content.leadingAnchor constraintEqualToAnchor:_scroll.contentLayoutGuide.leadingAnchor], [_content.trailingAnchor constraintEqualToAnchor:_scroll.contentLayoutGuide.trailingAnchor],
            [_content.widthAnchor constraintEqualToAnchor:_scroll.frameLayoutGuide.widthAnchor],
        ]];
        [self refreshState];
    }
    return self;
}
- (void)toggleBit:(int)bit {
    uint64_t flag = 1ull << bit;
    if (_mask & flag) {
        _mask &= ~flag;
        for (int i = 0; i < _orderLen; i++) if (_order[i] == bit) {
            for (int j = i; j + 1 < _orderLen; j++) _order[j] = _order[j + 1];
            _orderLen--; break;
        }
    } else {
        _mask |= flag;
        if (_orderLen < 16) _order[_orderLen++] = bit;
    }
    [self refreshState];
}
- (void)clearBits { _mask = 0; _orderLen = 0; _labelField.text = @""; [self refreshState]; }
- (NSString *)computedLabel {
    NSString *typed = [_labelField.text stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    if (typed.length) return typed;
    if (!_mask) return @"";
    if (_orderLen > 0) {
        NSMutableString *s = [NSMutableString string];
        for (int i = 0; i < _orderLen; i++) {
            int b = _order[i];
            if (!((_mask >> b) & 1ull)) continue;
            if (s.length) [s appendString:@"+"];
            [s appendString:dm_pad_edit_btn_names[b]];
        }
        if (s.length) return s;
    }
    return dm_pad_edit_default_label(_mask);
}
- (void)refreshState {
    int mode = (int)_modeSeg.selectedSegmentIndex;
    UIColor *accent = dm_macro_mode_accent(mode);
    for (int i = 0; i < 16; i++) {
        BOOL on = ((_mask >> k_macro_grid[i].bit) & 1ull) != 0;
        UIButtonConfiguration *c = on ? [UIButtonConfiguration filledButtonConfiguration] : [UIButtonConfiguration tintedButtonConfiguration];
        c.title = @(k_macro_grid[i].title); c.buttonSize = UIButtonConfigurationSizeSmall; c.cornerStyle = UIButtonConfigurationCornerStyleCapsule;
        c = dm_edit_flat_title(c, 13);   // a fresh configuration drops the pinned font: put it back
        if (on) { c.baseBackgroundColor = accent; c.baseForegroundColor = UIColor.blackColor; }
        else { c.baseBackgroundColor = [UIColor colorWithWhite:1 alpha:0.14]; c.baseForegroundColor = [UIColor colorWithWhite:0.92 alpha:1]; }
        _gridBtn[i].configuration = c;
    }
    NSString *lbl = [self computedLabel];
    NSString *badge = lbl.length ? [NSString stringWithFormat:@"  %@  ", lbl] : @"  Pick buttons  ";
    if (![badge isEqualToString:_previewBadge.text]) _minWidth = 0;
    _previewBadge.text = badge;
    _previewBadge.textColor = lbl.length ? accent : [UIColor colorWithWhite:0.6 alpha:1];
    _previewBadge.backgroundColor = [accent colorWithAlphaComponent:lbl.length ? 0.18 : 0.06];
    _previewBadge.layer.borderColor = [accent colorWithAlphaComponent:lbl.length ? 0.6 : 0.18].CGColor;
    _saveBtn.enabled = _mask != 0;
}
- (void)fieldBegan {
    if ([self.superview respondsToSelector:@selector(padEditMacroCardLifted:)]) [(id)self.superview padEditMacroCardLifted:YES];
}
- (void)fieldEnded {
    if ([self.superview respondsToSelector:@selector(padEditMacroCardLifted:)]) [(id)self.superview padEditMacroCardLifted:NO];
}
- (void)fieldReturn { [_labelField resignFirstResponder]; }
- (void)commitSave {
    if (!_mask) return;
    [self endEditing:YES];
    if (self.onSave) self.onSave(_mask, (int)_modeSeg.selectedSegmentIndex, [self computedLabel]);
}
- (CGSize)fittedSizeForWidth:(CGFloat)w maxHeight:(CGFloat)maxH {
    CGSize s = [_content systemLayoutSizeFittingSize:CGSizeMake(w - 28, UILayoutFittingCompressedSize.height) withHorizontalFittingPriority:UILayoutPriorityRequired verticalFittingPriority:UILayoutPriorityFittingSizeLevel];
    return CGSizeMake(w, fmin(ceil(s.height) + 24, maxH));
}
- (CGFloat)minimumUsableWidth {
    if (_minWidth <= 0) _minWidth = dm_edit_rows_width(_widthRows) + 28;
    return _minWidth;
}
- (void)touchesBegan:(NSSet<UITouch *> *)ts withEvent:(nullable UIEvent *)e { (void)ts; (void)e; [self endEditing:YES]; }
- (void)touchesMoved:(NSSet<UITouch *> *)ts withEvent:(nullable UIEvent *)e { (void)ts; (void)e; }
- (void)touchesEnded:(NSSet<UITouch *> *)ts withEvent:(nullable UIEvent *)e { (void)ts; (void)e; }
- (void)touchesCancelled:(NSSet<UITouch *> *)ts withEvent:(nullable UIEvent *)e { (void)ts; (void)e; }
@end

NS_ASSUME_NONNULL_END
