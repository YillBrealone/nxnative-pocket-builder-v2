// The Classic build's in-game Settings sheet.
//
// The newer engines put this in GameMenu.swift, reached from the in-game menu: the layout choice (2D / 3D) and
// "Edit Touch Layout" live there. The Classic (iOS 16/17) host has no in-game menu at all — its launcher
// (Launcher.swift) is shown once, before the game starts — so a player could only reach the layout switch through
// the layout button itself and the editor through a long press on it. This sheet gives the Classic build the same
// two entries, at the same place a player looks for them: Settings.
//
// It is presented by DmGamepad when the gear is tapped (padEditOpenSettings), sits above the pad in the same view,
// and writes the layout choice with the same NSUserDefaults key DmGamepad.m already uses, so the two stay in step.
#import <UIKit/UIKit.h>
#import "DmPadEnvPref.h"

// The layout values DmGamepad.m's nextLayout saves (0 = 2D, 1 = 3D, 2 = Tap).
enum { DM_PAD_SETTINGS_2D = 0, DM_PAD_SETTINGS_3D = 1, DM_PAD_SETTINGS_TAP = 2 };

@interface DmPadSettingsSheet : UIViewController
@property (nonatomic, copy) void (^onLayout)(int layout);   // 2D / 3D / Tap: applied now and saved for the next start
@property (nonatomic, copy) void (^onEditLayout)(void);     // opens the Touch Controls Layout Editor
@property (nonatomic, copy) void (^onOpacity)(CGFloat value);  // the pad opacity, saved by the editor state
@property (nonatomic, copy) void (^onClose)(void);
- (instancetype)initWithLayout:(int)layout tapAvailable:(BOOL)tapAvailable opacity:(CGFloat)opacity;
@end

@implementation DmPadSettingsSheet {
    UIVisualEffectView *_blur;
    UIView *_panel;
    UISegmentedControl *_modes;
    UISlider *_opacity;
    UILabel *_opacityValue;
    UILabel *_note;
    int _layout;
    BOOL _tapAvailable;
    CGFloat _padOpacity;   // the pad's saved opacity, before the slider is built
}

static UILabel *settings_label(NSString *text, CGFloat size, UIFontWeight weight, CGFloat alpha) {
    UILabel *l = [UILabel new];
    l.text = text; l.font = [UIFont systemFontOfSize:size weight:weight];
    l.textColor = [UIColor colorWithWhite:1 alpha:alpha];
    l.numberOfLines = 1; l.lineBreakMode = NSLineBreakByTruncatingTail;
    l.adjustsFontSizeToFitWidth = YES; l.minimumScaleFactor = 0.8;
    return l;
}

static UIButton *settings_button(NSString *title, NSString *symbol, BOOL prominent, UIColor *tint) {
    UIButtonConfiguration *c = prominent ? [UIButtonConfiguration filledButtonConfiguration] : [UIButtonConfiguration tintedButtonConfiguration];
    c.title = title;
    if (symbol) c.image = [UIImage systemImageNamed:symbol];
    c.imagePadding = 6;
    c.buttonSize = UIButtonConfigurationSizeMedium;
    c.cornerStyle = UIButtonConfigurationCornerStyleCapsule;
    c.contentInsets = NSDirectionalEdgeInsetsMake(9, 14, 9, 14);
    c.baseForegroundColor = prominent ? UIColor.blackColor : (tint ?: UIColor.whiteColor);
    if (prominent) c.baseBackgroundColor = tint ?: UIColor.whiteColor;
    c.titleLineBreakMode = NSLineBreakByClipping;
    UIButton *b = [UIButton buttonWithConfiguration:c primaryAction:nil];
    b.titleLabel.numberOfLines = 1;
    b.titleLabel.lineBreakMode = NSLineBreakByTruncatingTail;
    [b setContentCompressionResistancePriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];
    return b;
}

- (instancetype)initWithLayout:(int)layout tapAvailable:(BOOL)tapAvailable opacity:(CGFloat)opacity {
    if ((self = [super initWithNibName:nil bundle:nil])) {
        _layout = layout; _tapAvailable = tapAvailable; _padOpacity = opacity;
        self.modalPresentationStyle = UIModalPresentationOverFullScreen;
        self.modalTransitionStyle = UIModalTransitionStyleCrossDissolve;
    }
    return self;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.clearColor;

    _blur = [[UIVisualEffectView alloc] initWithEffect:[UIBlurEffect effectWithStyle:UIBlurEffectStyleSystemUltraThinMaterialDark]];
    _blur.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:_blur];
    [NSLayoutConstraint activateConstraints:@[
        [_blur.topAnchor constraintEqualToAnchor:self.view.topAnchor], [_blur.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor],
        [_blur.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor], [_blur.trailingAnchor constraintEqualToAnchor:self.view.trailingAnchor],
    ]];
    UITapGestureRecognizer *tapOut = [[UITapGestureRecognizer alloc] initWithTarget:self action:@selector(closeTapped)];
    [_blur addGestureRecognizer:tapOut];

    _panel = [UIView new];
    _panel.translatesAutoresizingMaskIntoConstraints = NO;
    _panel.backgroundColor = [UIColor colorWithRed:0.09 green:0.09 blue:0.11 alpha:0.97];
    _panel.layer.cornerRadius = 20;
    _panel.layer.borderWidth = 1;
    _panel.layer.borderColor = [UIColor colorWithWhite:1 alpha:0.16].CGColor;
    [self.view addSubview:_panel];
    // The panel is a fixed reading width on a phone, and always narrower than the safe area, so it fits the
    // landscape screen too (the game runs in landscape; 360 alone would over-constrain beside centreX).
    NSLayoutConstraint *wide = [_panel.widthAnchor constraintEqualToConstant:360];
    wide.priority = UILayoutPriorityDefaultHigh;
    [NSLayoutConstraint activateConstraints:@[
        [_panel.centerXAnchor constraintEqualToAnchor:self.view.centerXAnchor],
        [_panel.centerYAnchor constraintEqualToAnchor:self.view.centerYAnchor],
        wide,
        [_panel.widthAnchor constraintLessThanOrEqualToAnchor:self.view.safeAreaLayoutGuide.widthAnchor constant:-24],
        [_panel.topAnchor constraintGreaterThanOrEqualToAnchor:self.view.safeAreaLayoutGuide.topAnchor constant:8],
        [_panel.bottomAnchor constraintLessThanOrEqualToAnchor:self.view.safeAreaLayoutGuide.bottomAnchor constant:-8],
    ]];

    UILabel *title = settings_label(@"Settings", 17, UIFontWeightBold, 1);
    UIButton *close = settings_button(@"Done", nil, YES, [UIColor colorWithRed:0.35 green:0.82 blue:1 alpha:1]);
    [close addTarget:self action:@selector(closeTapped) forControlEvents:UIControlEventTouchUpInside];

    UIView *gap = [UIView new];
    [gap setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    UIStackView *header = [[UIStackView alloc] initWithArrangedSubviews:@[title, gap, close]];
    header.axis = UILayoutConstraintAxisHorizontal; header.spacing = 8; header.alignment = UIStackViewAlignmentCenter;

    UILabel *modeName = settings_label(@"On-screen controls", 13, UIFontWeightSemibold, 0.9);
    _modes = [[UISegmentedControl alloc] initWithItems:_tapAvailable ? @[@"2D", @"3D", @"Tap"] : @[@"2D", @"3D"]];
    _modes.selectedSegmentIndex = 0;
    if (_layout == DM_PAD_SETTINGS_3D) _modes.selectedSegmentIndex = 1;
    else if (_layout == DM_PAD_SETTINGS_TAP && _tapAvailable) _modes.selectedSegmentIndex = 2;
    [_modes addTarget:self action:@selector(modeChanged) forControlEvents:UIControlEventValueChanged];
    [_modes setContentCompressionResistancePriority:UILayoutPriorityDefaultHigh forAxis:UILayoutConstraintAxisHorizontal];

    UILabel *modeNote = settings_label(@"2D is the compact touch pad; 3D adds the stick-click buttons and the D-pad.", 11, UIFontWeightRegular, 0.55);
    modeNote.numberOfLines = 0;

    UIButton *edit = settings_button(@"Edit Touch Layout", @"slider.horizontal.below.rectangle", NO, [UIColor colorWithRed:0.35 green:0.82 blue:1 alpha:1]);
    [edit addTarget:self action:@selector(editTapped) forControlEvents:UIControlEventTouchUpInside];
    UILabel *editNote = settings_label(@"Move and resize every button, including A, B, X and Y one at a time.", 11, UIFontWeightRegular, 0.55);
    editNote.numberOfLines = 0;

    UILabel *opacityName = settings_label(@"Pad opacity", 13, UIFontWeightSemibold, 0.9);
    _opacity = [UISlider new];
    _opacity.minimumValue = 0.15f; _opacity.maximumValue = 1; _opacity.value = _padOpacity;
    _opacity.minimumTrackTintColor = [UIColor colorWithRed:0.35 green:0.82 blue:1 alpha:1];
    _opacityValue = settings_label(@"", 13, UIFontWeightMedium, 0.9);
    [_opacity addTarget:self action:@selector(opacityChanged) forControlEvents:UIControlEventValueChanged];
    UIStackView *opacityRow = [[UIStackView alloc] initWithArrangedSubviews:@[_opacity, _opacityValue]];
    opacityRow.axis = UILayoutConstraintAxisHorizontal; opacityRow.spacing = 10; opacityRow.alignment = UIStackViewAlignmentCenter;
    [_opacityValue.widthAnchor constraintEqualToConstant:48].active = YES;

    _note = settings_label(@"", 11, UIFontWeightRegular, 0.5);
    _note.numberOfLines = 0;

    UIStackView *body = [[UIStackView alloc] initWithArrangedSubviews:@[
        header,
        modeName, _modes, modeNote,
        edit, editNote,
        opacityName, opacityRow,
        _note,
    ]];
    body.axis = UILayoutConstraintAxisVertical; body.spacing = 8;
    [body setCustomSpacing:14 afterView:header];
    [body setCustomSpacing:14 afterView:modeNote];
    [body setCustomSpacing:14 afterView:editNote];
    [body setCustomSpacing:4 afterView:modeName];
    [body setCustomSpacing:4 afterView:opacityName];
    // A short landscape screen can ask for more height than the panel may take (the notes wrap at this width):
    // scroll the body instead of squeezing the words into columns.
    UIScrollView *scroll = [UIScrollView new];
    scroll.translatesAutoresizingMaskIntoConstraints = NO;
    scroll.alwaysBounceVertical = NO; scroll.showsVerticalScrollIndicator = NO;
    body.translatesAutoresizingMaskIntoConstraints = NO;
    [scroll addSubview:body];
    [_panel addSubview:scroll];
    [NSLayoutConstraint activateConstraints:@[
        [scroll.topAnchor constraintEqualToAnchor:_panel.topAnchor constant:16],
        [scroll.bottomAnchor constraintEqualToAnchor:_panel.bottomAnchor constant:-16],
        [scroll.leadingAnchor constraintEqualToAnchor:_panel.leadingAnchor constant:18],
        [scroll.trailingAnchor constraintEqualToAnchor:_panel.trailingAnchor constant:-18],
        [body.topAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.topAnchor],
        [body.bottomAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.bottomAnchor],
        [body.leadingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.leadingAnchor],
        [body.trailingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.trailingAnchor],
        [body.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor],
        [scroll.heightAnchor constraintLessThanOrEqualToConstant:400],
    ]];
    [self showOpacity];
}

- (void)viewWillAppear:(BOOL)animated {
    [super viewWillAppear:animated];
    [self showOpacity];
}

- (void)showOpacity {
    _opacityValue.text = [NSString stringWithFormat:@"%d%%", (int)lround(_opacity.value * 100)];
    NSString *kept = dm_pad_env_get_bool(@"DM_TOUCH_HAPTICS", YES) ? @"" : @"Touch feedback is off (DM_TOUCH_HAPTICS=0 in env.txt).";
    _note.text = kept.length ? kept : @"The layout choice is saved for this game and the next start.";
    _note.hidden = !_note.text.length;
}

- (void)modeChanged {
    NSInteger i = _modes.selectedSegmentIndex;   // 2D / 3D / Tap, in the order the items were built
    int layout = i == 0 ? DM_PAD_SETTINGS_2D : i == 1 ? DM_PAD_SETTINGS_3D : DM_PAD_SETTINGS_TAP;
    _layout = layout;
    if (self.onLayout) self.onLayout(layout);
}

- (void)opacityChanged {
    [self showOpacity];
    if (self.onOpacity) self.onOpacity(_opacity.value);
}

- (void)editTapped {
    if (self.onEditLayout) self.onEditLayout();
}

- (void)closeTapped {
    if (self.onClose) self.onClose();
}
@end
