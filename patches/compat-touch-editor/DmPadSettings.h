// The Classic build's in-game Settings sheet.
//
// The other two engines put this in GameMenu.swift, reached from a gear between the - and + buttons: the layout
// choice (2D / 3D), the on-screen pad's size and opacity, and "Edit Touch Layout" all live there. The Classic
// (iOS 16/17) host has no in-game menu at all — its launcher (Launcher.swift) is shown once, before the game
// starts — so a player could only reach the layout switch through the layout button itself and the editor
// through a long press on it. This sheet gives the Classic build the same gear and the same one-place Settings.
//
// It is presented by DmGamepad when the gear is tapped (padEditOpenSettings), sits above the pad in the same view,
// and writes the layout choice with the same NSUserDefaults key DmGamepad.m already uses, so the two stay in step.
#import <UIKit/UIKit.h>
#import "DmPadEnvPref.h"

// The layout values DmGamepad.m's setLayout: saves (0 = 2D, 1 = 3D, 2 = Tap).
enum { DM_PAD_SETTINGS_2D = 0, DM_PAD_SETTINGS_3D = 1, DM_PAD_SETTINGS_TAP = 2 };

@interface DmPadSettingsSheet : UIViewController
@property (nonatomic, copy) void (^onLayout)(int layout);      // 2D / 3D / Tap: applied now and saved for the next start
@property (nonatomic, copy) void (^onEditLayout)(void);        // opens the Touch Controls Layout Editor
@property (nonatomic, copy) void (^onOpacity)(CGFloat value);  // the pad opacity, saved by the editor state
@property (nonatomic, copy) void (^onScale)(CGFloat value);    // the whole pad's size, saved by the editor state
@property (nonatomic, copy) void (^onClose)(void);
- (instancetype)initWithLayout:(int)layout tapAvailable:(BOOL)tapAvailable
                       opacity:(CGFloat)opacity scale:(CGFloat)scale
                    opacityMin:(CGFloat)opacityMin scaleMin:(CGFloat)scaleMin scaleMax:(CGFloat)scaleMax;
@end

@implementation DmPadSettingsSheet {
    UIView *_panel;
    UISegmentedControl *_modes;
    UISlider *_scale, *_opacity;
    UILabel *_scaleValue, *_opacityValue, *_note;
    int _layout;
    BOOL _tapAvailable;
    CGFloat _padOpacity, _padScale, _opacityMin, _scaleMin, _scaleMax;
}

static UILabel *settings_label(NSString *text, CGFloat size, UIFontWeight weight, CGFloat alpha) {
    UILabel *l = [UILabel new];
    l.text = text; l.font = [UIFont systemFontOfSize:size weight:weight];
    l.textColor = [UIColor colorWithWhite:1 alpha:alpha];
    l.numberOfLines = 1; l.lineBreakMode = NSLineBreakByTruncatingTail;
    l.adjustsFontSizeToFitWidth = YES; l.minimumScaleFactor = 0.8;
    return l;
}

static UILabel *settings_note(NSString *text) {
    UILabel *l = settings_label(text, 11, UIFontWeightRegular, 0.55);
    l.numberOfLines = 0; l.adjustsFontSizeToFitWidth = NO;
    return l;
}

static UIButton *settings_button(NSString *title, NSString *symbol, BOOL prominent, UIColor *tint) {
    UIButtonConfiguration *c = prominent ? [UIButtonConfiguration filledButtonConfiguration]
                                         : [UIButtonConfiguration tintedButtonConfiguration];
    c.title = title;
    if (symbol) c.image = [UIImage systemImageNamed:symbol];
    c.imagePadding = 6;
    c.buttonSize = UIButtonConfigurationSizeMedium;
    c.cornerStyle = UIButtonConfigurationCornerStyleCapsule;
    c.contentInsets = NSDirectionalEdgeInsetsMake(9, 14, 9, 14);
    c.baseForegroundColor = prominent ? UIColor.blackColor : (tint ?: UIColor.whiteColor);
    if (prominent) c.baseBackgroundColor = tint ?: UIColor.whiteColor;
    c.titleLineBreakMode = NSLineBreakByClipping;   // never a column of letters
    UIButton *b = [UIButton buttonWithConfiguration:c primaryAction:nil];
    b.titleLabel.numberOfLines = 1;
    b.titleLabel.lineBreakMode = NSLineBreakByTruncatingTail;
    [b setContentCompressionResistancePriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];
    return b;
}

// A labelled slider row: fixed-width name, the slider, a fixed-width value.
static UIStackView *settings_slider_row(UILabel *name, UISlider *slider, UILabel *value) {
    name.font = [UIFont systemFontOfSize:13 weight:UIFontWeightMedium];
    name.textColor = [UIColor colorWithWhite:1 alpha:0.9];
    [name.widthAnchor constraintEqualToConstant:86].active = YES;
    value.font = [UIFont monospacedDigitSystemFontOfSize:13 weight:UIFontWeightMedium];
    value.textColor = [UIColor colorWithWhite:1 alpha:0.9];
    value.textAlignment = NSTextAlignmentRight;
    [value.widthAnchor constraintEqualToConstant:46].active = YES;
    UIStackView *row = [[UIStackView alloc] initWithArrangedSubviews:@[name, slider, value]];
    row.axis = UILayoutConstraintAxisHorizontal; row.spacing = 8; row.alignment = UIStackViewAlignmentCenter;
    return row;
}

- (instancetype)initWithLayout:(int)layout tapAvailable:(BOOL)tapAvailable
                       opacity:(CGFloat)opacity scale:(CGFloat)scale
                    opacityMin:(CGFloat)opacityMin scaleMin:(CGFloat)scaleMin scaleMax:(CGFloat)scaleMax {
    if ((self = [super initWithNibName:nil bundle:nil])) {
        _layout = layout; _tapAvailable = tapAvailable;
        _padOpacity = opacity; _padScale = scale; _opacityMin = opacityMin; _scaleMin = scaleMin; _scaleMax = scaleMax;
        self.modalPresentationStyle = UIModalPresentationOverFullScreen;
        self.modalTransitionStyle = UIModalTransitionStyleCrossDissolve;
    }
    return self;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.clearColor;

    UIControl *dim = [UIControl new];   // a tap anywhere outside the panel closes the sheet
    dim.translatesAutoresizingMaskIntoConstraints = NO;
    dim.backgroundColor = [UIColor colorWithWhite:0 alpha:0.45];
    [dim addTarget:self action:@selector(closeTapped) forControlEvents:UIControlEventTouchUpInside];
    [self.view addSubview:dim];
    [NSLayoutConstraint activateConstraints:@[
        [dim.topAnchor constraintEqualToAnchor:self.view.topAnchor], [dim.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor],
        [dim.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor], [dim.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
    ]];

    _panel = [UIView new];
    _panel.translatesAutoresizingMaskIntoConstraints = NO;
    _panel.backgroundColor = [UIColor colorWithRed:0.09 green:0.09 blue:0.11 alpha:0.98];
    _panel.layer.cornerRadius = 20;
    _panel.layer.borderWidth = 1;
    _panel.layer.borderColor = [UIColor colorWithWhite:1 alpha:0.16].CGColor;
    [self.view addSubview:_panel];

    UIColor *cyan = [UIColor colorWithRed:0.35 green:0.82 blue:1 alpha:1];

    UILabel *title = settings_label(@"Settings", 17, UIFontWeightBold, 1);
    UIButton *done = settings_button(@"Done", nil, YES, cyan);
    [done addTarget:self action:@selector(closeTapped) forControlEvents:UIControlEventTouchUpInside];
    UIView *titleGap = [UIView new];
    [titleGap setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    UIStackView *header = [[UIStackView alloc] initWithArrangedSubviews:@[title, titleGap, done]];
    header.axis = UILayoutConstraintAxisHorizontal; header.spacing = 8; header.alignment = UIStackViewAlignmentCenter;

    // --- On-screen controls: 2D / 3D (and Tap in handheld), the same choice as the other engines' menu ---
    UILabel *modeName = settings_label(@"On-screen controls", 13, UIFontWeightSemibold, 0.92);
    [modeName setContentHuggingPriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];
    NSArray *items = _tapAvailable ? @[@"2D", @"3D", @"Tap"] : @[@"2D", @"3D"];
    _modes = [[UISegmentedControl alloc] initWithItems:items];
    _modes.selectedSegmentIndex = (_layout == DM_PAD_SETTINGS_3D) ? 1 : (_layout == DM_PAD_SETTINGS_TAP && _tapAvailable) ? 2 : 0;
    _modes.selectedSegmentTintColor = cyan;
    [_modes setTitleTextAttributes:@{NSForegroundColorAttributeName: UIColor.blackColor, NSFontAttributeName: [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold]}
                          forState:UIControlStateSelected];
    [_modes setTitleTextAttributes:@{NSForegroundColorAttributeName: UIColor.whiteColor, NSFontAttributeName: [UIFont systemFontOfSize:13 weight:UIFontWeightMedium]}
                          forState:UIControlStateNormal];
    [_modes addTarget:self action:@selector(modeChanged) forControlEvents:UIControlEventValueChanged];
    UIView *modeGap = [UIView new];
    [modeGap setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    UIStackView *modeRow = [[UIStackView alloc] initWithArrangedSubviews:@[modeName, modeGap, _modes]];
    modeRow.axis = UILayoutConstraintAxisHorizontal; modeRow.spacing = 8; modeRow.alignment = UIStackViewAlignmentCenter;
    UILabel *modeNote = settings_note(@"2D is the compact touch pad. 3D adds the stick-click buttons and the D-pad.");

    // --- Pad size and opacity: the same two sliders the editor's own card has ---
    UILabel *scaleName = settings_label(@"Pad size", 13, UIFontWeightMedium, 0.9);
    _scale = [UISlider new];
    _scale.minimumValue = _scaleMin; _scale.maximumValue = _scaleMax; _scale.value = _padScale;
    _scale.minimumTrackTintColor = cyan;
    [_scale addTarget:self action:@selector(scaleChanged) forControlEvents:UIControlEventValueChanged];
    _scaleValue = settings_label(@"", 13, UIFontWeightMedium, 0.92);
    UIStackView *scaleRow = settings_slider_row(scaleName, _scale, _scaleValue);

    UILabel *opacityName = settings_label(@"Pad opacity", 13, UIFontWeightMedium, 0.9);
    _opacity = [UISlider new];
    _opacity.minimumValue = _opacityMin; _opacity.maximumValue = 1; _opacity.value = _padOpacity;
    _opacity.minimumTrackTintColor = cyan;
    [_opacity addTarget:self action:@selector(opacityChanged) forControlEvents:UIControlEventValueChanged];
    _opacityValue = settings_label(@"", 13, UIFontWeightMedium, 0.92);
    UIStackView *opacityRow = settings_slider_row(opacityName, _opacity, _opacityValue);

    // --- The editor ---
    UIButton *edit = settings_button(@"Edit Touch Layout", @"slider.horizontal.below.rectangle", NO, cyan);
    [edit addTarget:self action:@selector(editTapped) forControlEvents:UIControlEventTouchUpInside];
    UILabel *editNote = settings_note(@"Move and resize every button, including A, B, X and Y one at a time.");

    _note = settings_note(@"");
    _note.hidden = YES;

    UIStackView *body = [[UIStackView alloc] initWithArrangedSubviews:@[
        header,
        modeRow, modeNote,
        scaleRow, opacityRow,
        edit, editNote,
        _note,
    ]];
    body.axis = UILayoutConstraintAxisVertical; body.spacing = 10;
    [body setCustomSpacing:16 afterView:header];
    [body setCustomSpacing:6 afterView:modeRow];
    [body setCustomSpacing:16 afterView:modeNote];
    [body setCustomSpacing:16 afterView:editNote];
    body.translatesAutoresizingMaskIntoConstraints = NO;
    [_panel addSubview:body];

    // The panel is as tall as its content and as wide as a phone card, and always inside the safe area. No scroll
    // view: the sheet has few rows and the panel is centred. (A scroll view with no height of its own collapsed the
    // whole panel to its padding, which drew a thin dark bar instead of a sheet.)
    NSLayoutConstraint *wide = [_panel.widthAnchor constraintEqualToConstant:380];
    wide.priority = UILayoutPriorityDefaultHigh;
    [NSLayoutConstraint activateConstraints:@[
        [body.topAnchor constraintEqualToAnchor:_panel.topAnchor constant:18],
        [body.bottomAnchor constraintEqualToAnchor:_panel.bottomAnchor constant:-18],
        [body.leadingAnchor constraintEqualToAnchor:_panel.leadingAnchor constant:18],
        [body.trailingAnchor constraintEqualToAnchor:_panel.trailingAnchor constant:-18],
        [_panel.centerXAnchor constraintEqualToAnchor:self.view.centerXAnchor],
        [_panel.centerYAnchor constraintEqualToAnchor:self.view.centerYAnchor],
        wide,
        [_panel.widthAnchor constraintGreaterThanOrEqualToConstant:300],
        [_panel.widthAnchor constraintLessThanOrEqualToAnchor:self.view.safeAreaLayoutGuide.widthAnchor constant:-24],
        [_panel.heightAnchor constraintLessThanOrEqualToAnchor:self.view.safeAreaLayoutGuide.heightAnchor constant:-24],
    ]];
    [self showValues];
}

- (void)showValues {
    _scaleValue.text = [NSString stringWithFormat:@"%d%%", (int)lround(_scale.value * 100)];
    _opacityValue.text = [NSString stringWithFormat:@"%d%%", (int)lround(_opacity.value * 100)];
    NSMutableArray<NSString *> *lines = [NSMutableArray array];
    if (dm_pad_env_get_bool(@"DM_TOUCH_HAPTICS", YES) == NO) [lines addObject:@"Touch feedback is off (DM_TOUCH_HAPTICS=0 in env.txt)."];
    [lines addObject:@"Layout, size and opacity are saved for this game and the next start."];
    _note.text = [lines componentsJoinedByString:@"\n"];
    _note.hidden = NO;
}

- (void)modeChanged {
    NSInteger i = _modes.selectedSegmentIndex;   // 2D / 3D / Tap, in the order the items were built
    _layout = i == 0 ? DM_PAD_SETTINGS_2D : i == 1 ? DM_PAD_SETTINGS_3D : DM_PAD_SETTINGS_TAP;
    if (self.onLayout) self.onLayout(_layout);
}

- (void)scaleChanged {
    if (fabs(_scale.value - 1) < 0.02) _scale.value = 1;   // a gentle snap to 100%
    [self showValues];
    if (self.onScale) self.onScale(_scale.value);
}

- (void)opacityChanged {
    if (_opacity.value > 0.975) _opacity.value = 1;
    [self showValues];
    if (self.onOpacity) self.onOpacity(_opacity.value);
}

- (void)editTapped { if (self.onEditLayout) self.onEditLayout(); }
- (void)closeTapped { if (self.onClose) self.onClose(); }
@end
