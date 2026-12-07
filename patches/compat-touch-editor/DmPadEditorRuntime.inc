// The Touch Controls Layout Editor's runtime, included inside @implementation DmGamepad (DmPadEditor.h has the model and the cards).
//
// The two compat front ends differ in where their geometry comes from, so this file asks the host for it through a handful of methods:
//   - (int)padEditSet;                        which saved set is being edited (DM_PAD_EDIT_SET_2D / _3D)
//   - (void)padEditGeometryChanged;            the edits changed: recompute the controls and lay them out again
//   - (CGPoint)padEditCenterOf:(int)c;         where control c is drawn
//   - (CGFloat)padEditRadiusOf:(int)c;         how big control c is drawn
//   - (BOOL)padEditShown:(int)c;               whether control c is shown in this layout
//   - (CGPoint)padEditMacroHome:(int)i;        the slot macro button i starts in
//   - (CGFloat)padEditUnit;                    the layout unit u (the front end's own)
// Everything else (selecting, dragging, saving, the cards, the macro buttons) lives here, so both builds behave the same.

// ---- State ----

- (DmPadEditState *)padEditState {
    if (!_padEdit) _padEdit = [[DmPadEditState alloc] initWithScope:@"DmPadEditor"];
    int set = [self padEditSet];
    if (_padEdit.set != set) [_padEdit selectSet:set];
    return _padEdit;
}

- (int)padEditSet { return _full ? DM_PAD_EDIT_SET_3D : DM_PAD_EDIT_SET_2D; }

// The pad's saved opacity, brighter while the editor is open so the player can see what is being edited.
- (void)padEditApplyOpacity {
    if (!_controls) return;
    CGFloat o = [self padEditState].opacity;
    if (_padEditing) o = fmax(o, 0.8);
    _controls.allowsGroupOpacity = NO;
    _controls.opacity = (float)o;
}

- (void)padEditSetup {   // from init, once the controls layer exists
    [self padEditApplyOpacity];
}

// ---- Custom macro buttons ----

- (void)padEditMakeMacroLayers {
    for (int i = 0; i < DM_PAD_MACRO_MAX; i++) {
        if (_padMacroLayer[i]) continue;
        _padMacroLayer[i] = shape(_controls); _padMacroLayer[i].hidden = YES;
        _padMacroLabel[i] = label(_padMacroLayer[i], @"");
        _padMacroBadge[i] = label(_padMacroLayer[i], @""); _padMacroBadge[i].hidden = YES;
    }
}

- (CGPoint)padEditMacroCenter:(int)i {
    DmPadEditState *st = [self padEditState];
    CGPoint home = [self padEditMacroHome:i];
    if ((NSUInteger)i >= st.macros.count) return home;
    DmPadEditMacro *m = st.macros[i];
    return CGPointMake(home.x + m.dx, home.y + m.dy);
}

- (CGFloat)padEditMacroRadius:(int)i {
    DmPadEditState *st = [self padEditState];
    CGFloat s = st.scale;
    if ((NSUInteger)i < st.macros.count) s *= st.macros[i].scale;
    return 26 * [self padEditUnit] * fmax(DM_PAD_SCALE_MIN, fmin(DM_PAD_SCALE_MAX, s));
}

// Called from layoutSubviews: draws the macro buttons of the current layout mode.
- (void)padEditLayoutMacros {
    if (!_controls) return;
    DmPadEditState *st = [self padEditState];
    NSArray<DmPadEditMacro *> *macros = st.macros;
    [self padEditMakeMacroLayers];
    [CATransaction begin]; [CATransaction setDisableActions:YES];
    for (int i = 0; i < DM_PAD_MACRO_MAX; i++) {
        BOOL active = (NSUInteger)i < macros.count && !_tap && !_padOff;
        _padMacroLayer[i].hidden = !active;
        if (!active) continue;
        DmPadEditMacro *m = macros[i];
        CGPoint c = [self padEditMacroCenter:i];
        CGFloat r = [self padEditMacroRadius:i];
        setPath(_padMacroLayer[i], circlePath(c, r));
        CGFloat mu = r / (26 * fmax([self padEditUnit], 0.1));
        placeLabel(_padMacroLabel[i], CGPointMake(c.x, c.y - r * 0.1), fmax(8, 15 * mu));
        _padMacroLabel[i].string = [m shownLabel];
        BOOL tagged = m.mode == DM_PAD_MACRO_TOGGLE || m.mode == DM_PAD_MACRO_TURBO;
        _padMacroBadge[i].hidden = !tagged;
        if (tagged) {
            _padMacroBadge[i].string = m.mode == DM_PAD_MACRO_TOGGLE ? @"TGL" : @"TRB";
            placeLabel(_padMacroBadge[i], CGPointMake(c.x, c.y + r * 0.5), fmax(6, 8 * mu));
        }
        BOOL on = ((_padMacroShow >> i) & 1u) != 0;
        _padMacroLayer[i].fillColor = (on ? [UIColor colorWithRed:0.35 green:0.84 blue:1.0 alpha:0.6] : k_idle).CGColor;
    }
    [CATransaction commit];
}

- (int)padEditMacroHitAt:(CGPoint)p {
    DmPadEditState *st = [self padEditState];
    NSArray<DmPadEditMacro *> *macros = st.macros;
    if (_tap || _padOff) return -1;
    int best = -1; CGFloat bestRatio = 1;
    for (NSUInteger i = 0; i < macros.count && i < DM_PAD_MACRO_MAX; i++) {
        CGFloat r = [self padEditMacroRadius:(int)i];
        CGFloat d = hypot(p.x - [self padEditMacroCenter:(int)i].x, p.y - [self padEditMacroCenter:(int)i].y);
        if (d <= r * 1.15 && d / fmax(r, 1) <= bestRatio) { bestRatio = d / fmax(r, 1); best = (int)i; }
    }
    return best;
}

// A touch-down on a macro button. Toggle latches here, Turbo starts its phase, Hold presses while it is held.
- (BOOL)padEditMacroBegin:(UITouch *)t at:(CGPoint)p {
    int idx = [self padEditMacroHitAt:p];
    if (idx < 0) return NO;
    [_owner setObject:@(C_MACRO | (uint64_t)idx << 8) forKey:t];
    DmPadEditMacro *m = [self padEditState].macros[(NSUInteger)idx];
    if (m.mode == DM_PAD_MACRO_TOGGLE) _padMacroLatched ^= (1u << (uint32_t)idx);
    else if (m.mode == DM_PAD_MACRO_TURBO) _padTurboPhase = YES;
    return YES;
}

- (uint32_t)padEditMacroHeld {
    uint32_t held = 0;
    for (UITouch *t in _owner) {
        uint64_t v = [_owner objectForKey:t].unsignedLongLongValue;
        if ((v & 0xff) == C_MACRO) held |= 1u << (uint32_t)(v >> 8);
    }
    return held;
}

- (void)padEditStopTurbo {
    if (_padTurboTimer) { dispatch_source_cancel(_padTurboTimer); _padTurboTimer = nil; }
    _padTurboPhase = NO;
}

- (void)padEditStartTurbo {
    _padTurboPhase = YES;
    __weak DmGamepad *weak = self;
    dispatch_source_t timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
    dispatch_source_set_timer(timer, dispatch_time(DISPATCH_TIME_NOW, 45 * NSEC_PER_MSEC), 45 * NSEC_PER_MSEC, 5 * NSEC_PER_MSEC);
    dispatch_source_set_event_handler(timer, ^{
        DmGamepad *s = weak; if (!s) return;
        s->_padTurboPhase = !s->_padTurboPhase;
        [s recompute];
    });
    _padTurboTimer = timer;
    dispatch_resume(timer);
}

// The buttons the macro buttons add, from the touches holding them (called from recompute).
- (uint64_t)padEditMacroBits {
    NSArray<DmPadEditMacro *> *macros = [self padEditState].macros;
    uint32_t held = [self padEditMacroHeld];
    uint64_t bits = 0; BOOL turbo = NO; uint32_t shown = 0;
    for (NSUInteger i = 0; i < macros.count && i < DM_PAD_MACRO_MAX; i++) {
        DmPadEditMacro *m = macros[i];
        BOOL down = ((held >> i) & 1u) != 0;
        if (m.mode == DM_PAD_MACRO_TOGGLE) {
            if ((_padMacroLatched >> i) & 1u) { bits |= m.mask; shown |= 1u << i; }
        } else if (m.mode == DM_PAD_MACRO_TURBO) {
            if (down) { turbo = YES; if (_padTurboPhase) { bits |= m.mask; shown |= 1u << i; } }
        } else if (down) {
            bits |= m.mask; shown |= 1u << i;
        }
    }
    BOOL changed = shown != _padMacroShow;
    _padMacroShow = shown;
    if (changed) [self padEditLayoutMacros];
    if (turbo && !_padTurboTimer) [self padEditStartTurbo];
    else if (!turbo && _padTurboTimer) [self padEditStopTurbo];
    return bits;
}

// ---- The editor ----

- (void)padEditSyncCard {   // the card follows the selection
    if (!_padEditCard) return;
    DmPadEditState *st = [self padEditState];
    BOOL macro = _padEditMacro >= 0 && (NSUInteger)_padEditMacro < st.macros.count;
    BOOL has = _padEditSel >= 0 && _padEditSel < DM_PAD_EDIT_N;
    NSString *name = macro ? [st.macros[(NSUInteger)_padEditMacro] shownLabel] : has ? dm_pad_edit_name(_padEditSel) : @"";
    CGFloat scale = macro ? st.macros[(NSUInteger)_padEditMacro].scale * st.scale : has ? [st effectiveScale:_padEditSel] : st.scale;
    [_padEditCard setSelectionName:name isMacro:macro hasSelection:(has || macro) scale:scale opacity:st.opacity
                              apart:st.splitABXY macroCount:(int)st.macros.count];
    [self padEditPlaceCard];
}

- (void)padEditSelect:(int)c {
    if (c >= 0 && c < DM_PAD_EDIT_N && ![self padEditShown:c]) c = -1;
    _padEditSel = c;
    _padEditMacro = -1;
    [self padEditSyncCard];
    [self padEditChrome];
}

- (void)padEditChrome {   // the selection's outline, and the dim behind the card
    if (!_padEditHalo) return;
    if (_padEditSel < 0 || _padEditSel >= DM_PAD_EDIT_N || ![self padEditShown:_padEditSel]) { _padEditHalo.hidden = YES; return; }
    CGPoint c = [self padEditCenterOf:_padEditSel];
    CGFloat r = [self padEditRadiusOf:_padEditSel] + 7;
    [CATransaction begin]; [CATransaction setDisableActions:YES];
    _padEditHalo.hidden = NO;
    setPath(_padEditHalo, circlePath(c, r));
    [CATransaction commit];
}

- (void)padEditBuildCard {
    DmPadEditState *st = [self padEditState];
    if (!_padEditCard) {
        DmPadEditCard *card = [[DmPadEditCard alloc] initWithScale:st.scale opacity:st.opacity apart:st.splitABXY
                                                               min:DM_PAD_SCALE_MIN max:DM_PAD_SCALE_MAX opacityMin:DM_PAD_OPACITY_MIN];
        __weak DmGamepad *weak = self;
        card.onSize = ^(CGFloat v) {
            DmGamepad *s = weak; if (!s) return;
            DmPadEditState *state = [s padEditState];
            if (s->_padEditMacro >= 0) { [state setScale:v forMacroAtIndex:(NSUInteger)s->_padEditMacro]; }
            else if (s->_padEditSel >= 0 && s->_padEditSel < DM_PAD_EDIT_N) {
                [state setScale:state.scale > 0 ? v / state.scale : 1 forControl:s->_padEditSel];
            } else {
                state.scale = fmax(DM_PAD_SCALE_MIN, fmin(DM_PAD_SCALE_MAX, v));
                [state save];
            }
            [state save];
            [s padEditGeometryChanged];
            [s padEditSyncCard];
        };
        card.onOpacity = ^(CGFloat v) {
            DmGamepad *s = weak; if (!s) return;
            DmPadEditState *state = [s padEditState];
            state.opacity = fmax(DM_PAD_OPACITY_MIN, fmin(1, v));
            [state save];
            [s padEditApplyOpacity];
            [s padEditSyncCard];
        };
        card.onApart = ^(BOOL on) {
            DmGamepad *s = weak; if (!s) return;
            DmPadEditState *state = [s padEditState];
            state.splitABXY = on;
            [state save];
            [s padEditGeometryChanged];
            [s padEditSyncCard];
        };
        card.onSelectAll = ^{ DmGamepad *s = weak; if (s) [s padEditSelect:-1]; };
        card.onResetItem = ^ {
            DmGamepad *s = weak; if (!s) return;
            if (s->_padEditSel < 0 || s->_padEditSel >= DM_PAD_EDIT_N) return;
            [[s padEditState] resetControl:s->_padEditSel];
            [s padEditGeometryChanged];
            [s padEditSyncCard];
        };
        card.onAddMacro = ^{ DmGamepad *s = weak; if (s) [s padEditOpenMacro:-1]; };
        card.onEditMacro = ^{ DmGamepad *s = weak; if (s) [s padEditOpenMacro:s->_padEditMacro]; };
        card.onDeleteMacro = ^ {
            DmGamepad *s = weak; if (!s) return;
            if (s->_padEditMacro < 0) return;
            [[s padEditState] removeMacroAtIndex:(NSUInteger)s->_padEditMacro];
            s->_padEditMacro = -1;
            [s padEditGeometryChanged];
            [s padEditLayoutMacros];
            [s padEditSyncCard];
        };
        card.onReset = ^(BOOL includeMacros) {
            DmGamepad *s = weak; if (!s) return;
            [[s padEditState] resetAll:includeMacros];
            s->_padEditSel = -1; s->_padEditMacro = -1;
            [s padEditGeometryChanged];
            [s padEditApplyOpacity];
            [s padEditLayoutMacros];
            [s padEditSyncCard];
        };
        card.onCancel = ^{ DmGamepad *s = weak; if (s) [s padEditEndUI:NO]; };
        card.onDone = ^{ DmGamepad *s = weak; if (s) [s padEditEndUI:YES]; };
        _padEditCard = card;
        [self addSubview:card];
    }
}

- (void)padEditOpenMacro:(int)idx {
    DmPadEditState *st = [self padEditState];
    BOOL editing = idx >= 0 && (NSUInteger)idx < st.macros.count;
    if (!editing && st.macros.count >= DM_PAD_MACRO_MAX) return;
    DmPadEditMacro *m = editing ? st.macros[(NSUInteger)idx] : nil;
    _padMacroEdit = idx;
    if (_padMacroCard) [_padMacroCard removeFromSuperview];
    DmPadMacroCard *card = [[DmPadMacroCard alloc] initWithMask:m ? m.mask : 0 mode:m ? m.mode : DM_PAD_MACRO_HOLD
                                                           label:m ? m.label : @"" editing:editing];
    __weak DmGamepad *weak = self;
    card.onSave = ^(uint64_t mask, int mode, NSString *label) {
        DmGamepad *s = weak; if (!s) return;
        DmPadEditState *state = [s padEditState];
        if (s->_padMacroEdit >= 0 && (NSUInteger)s->_padMacroEdit < state.macros.count) {
            DmPadEditMacro *item = state.macros[(NSUInteger)s->_padMacroEdit];
            item.mask = mask; item.mode = mode; item.label = label ?: @"";
            [state save];
        } else {
            DmPadEditMacro *item = [DmPadEditMacro new];
            item.mask = mask; item.mode = mode; item.label = label ?: @"";
            [state addMacro:item];
            s->_padEditMacro = (int)state.macros.count - 1;
        }
        s->_padMacroEdit = -1;
        [s padEditCloseMacroCard];
        [s padEditGeometryChanged];
        [s padEditLayoutMacros];
        [s padEditSyncCard];
    };
    card.onDelete = ^ {
        DmGamepad *s = weak; if (!s) return;
        if (s->_padMacroEdit < 0) return;
        [[s padEditState] removeMacroAtIndex:(NSUInteger)s->_padMacroEdit];
        s->_padMacroEdit = -1; s->_padEditMacro = -1;
        [s padEditCloseMacroCard];
        [s padEditGeometryChanged];
        [s padEditLayoutMacros];
        [s padEditSyncCard];
    };
    card.onCancel = ^{ DmGamepad *s = weak; if (s) { s->_padMacroEdit = -1; [s padEditCloseMacroCard]; } };
    _padMacroCard = card;
    [self addSubview:card];
    [self padEditPlaceMacroCard:NO];
}

- (void)padEditCloseMacroCard {
    if (_padMacroCard) { [_padMacroCard endEditing:YES]; [_padMacroCard removeFromSuperview]; _padMacroCard = nil; }
    _padMacroLifted = NO;
}
- (void)padEditMacroCardLifted:(BOOL)lifted { _padMacroLifted = lifted; [self padEditPlaceMacroCard:lifted]; }

// The cards sit inside the safe area, clear of the bottom, never wider than the screen.
- (CGRect)padEditSafe { return UIEdgeInsetsInsetRect(self.bounds, self.safeAreaInsets); }

- (void)padEditPlaceCard {
    if (!_padEditCard) return;
    CGRect s = [self padEditSafe];
    if (CGRectIsEmpty(s)) s = self.bounds;
    CGFloat maxW = MAX(200, s.size.width - 16);
    CGFloat w = fmin(MAX([_padEditCard minimumUsableWidth], 320), maxW);
    CGSize size = [_padEditCard fittedSizeForWidth:w];
    CGFloat maxH = MAX(120, s.size.height - 16);
    size.height = fmin(size.height, maxH);
    if (!_padEditCardPlaced) {
        _padEditCardPlaced = YES;
        _padEditCard.bounds = CGRectMake(0, 0, size.width, size.height);
        _padEditCard.center = CGPointMake(CGRectGetMidX(s), CGRectGetMaxY(s) - size.height / 2 - 8);
    } else {
        _padEditCard.bounds = CGRectMake(0, 0, size.width, size.height);
    }
    CGPoint c = _padEditCard.center;
    c.x = fmin(fmax(c.x, CGRectGetMinX(s) + size.width / 2), CGRectGetMaxX(s) - size.width / 2);
    c.y = fmin(fmax(c.y, CGRectGetMinY(s) + size.height / 2), CGRectGetMaxY(s) - size.height / 2);
    _padEditCard.center = c;
}

- (void)padEditPlaceMacroCard:(BOOL)lifted {
    if (!_padMacroCard) return;
    CGRect s = [self padEditSafe];
    if (CGRectIsEmpty(s)) s = self.bounds;
    CGFloat maxW = MAX(200, s.size.width - 16);
    CGFloat w = fmin(MAX([_padMacroCard minimumUsableWidth], 320), maxW);
    CGFloat maxH = MAX(160, s.size.height - (lifted ? 320 : 40));
    CGSize size = [_padMacroCard fittedSizeForWidth:w maxHeight:maxH];
    _padMacroCard.bounds = CGRectMake(0, 0, size.width, size.height);
    _padMacroCard.center = CGPointMake(CGRectGetMidX(s), lifted ? CGRectGetMinY(s) + size.height / 2 + 12
                                                               : CGRectGetMidY(s) - 20);
}

- (int)padEditControlAtPoint:(CGPoint)p {   // the control drawn nearest to p, its own grab radius honoured
    int best = -1; CGFloat bestRatio = 1;
    for (int c = 0; c < DM_PAD_EDIT_N; c++) {
        if (![self padEditShown:c]) continue;
        if (c == DM_PAD_EDIT_FACE && [self padEditState].splitABXY) continue;   // the diamond is edited key by key
        if (c >= DM_PAD_EDIT_A && c <= DM_PAD_EDIT_Y && ![self padEditState].splitABXY) continue;
        CGPoint ctr = [self padEditCenterOf:c];
        CGFloat r = [self padEditRadiusOf:c];
        CGFloat d = hypot(p.x - ctr.x, p.y - ctr.y);
        CGFloat ratio = d / fmax(r * 1.25, 22);
        if (ratio <= bestRatio) { bestRatio = ratio; best = c; }
    }
    if (best < 0) {   // nothing hit: the nearest control within a wider reach, so a small button stays easy to pick
        CGFloat nearest = 60;
        for (int c = 0; c < DM_PAD_EDIT_N; c++) {
            if (![self padEditShown:c]) continue;
            CGFloat d = hypot(p.x - [self padEditCenterOf:c].x, p.y - [self padEditCenterOf:c].y);
            if (d < nearest) { nearest = d; best = c; }
        }
    }
    return best;
}

- (void)padEditBeginUI {
    if (_padEditing) return;
    if (_tap || _padOff) return;
    _padEditing = YES;
    _padEditSel = -1; _padEditMacro = -1; _padEditCardPlaced = NO;
    [self reset];
    if (!_padScrim) {
        _padScrim = [CALayer layer];
        _padScrim.backgroundColor = [UIColor colorWithWhite:0 alpha:0.34].CGColor;
        [self.layer addSublayer:_padScrim];
    }
    _padScrim.frame = self.layer.bounds; _padScrim.hidden = NO;
    if (!_padEditHalo) {
        _padEditHalo = [CAShapeLayer layer];
        _padEditHalo.fillColor = UIColor.clearColor.CGColor;
        _padEditHalo.strokeColor = [UIColor colorWithRed:0.35 green:0.82 blue:1.0 alpha:0.95].CGColor;
        _padEditHalo.lineWidth = 2;
        _padEditHalo.lineDashPattern = @[@6, @5];
        _padEditHalo.hidden = YES;
        [self.layer addSublayer:_padEditHalo];
    }
    [self padEditBuildCard];
    [self padEditApplyOpacity];
    [self padEditGeometryChanged];   // the controls may be hidden or dimmed outside the editor
    [self padEditLayoutMacros];
    [self padEditPlaceCard];
    [self padEditSyncCard];
    [self padEditChrome];
    LOG("front end: touch controls layout editor opened");
}

- (void)padEditEndUI:(BOOL)save {
    if (!_padEditing) return;
    if (save) [[self padEditState] save]; else [[self padEditState] reload];
    _padEditing = NO;
    _padEditSel = -1; _padEditMacro = -1; _padMacroEdit = -1;
    _padEditTouch = nil;
    [self padEditCloseMacroCard];
    if (_padEditCard) { [_padEditCard removeFromSuperview]; _padEditCard = nil; }
    _padEditCardPlaced = NO;
    _padScrim.hidden = YES; _padEditHalo.hidden = YES;
    [self padEditApplyOpacity];
    [self padEditGeometryChanged];
    [self padEditLayoutMacros];
    LOG("front end: touch controls layout editor closed (%s)", save ? "saved" : "cancelled");
}

// ---- Touches while the editor is open ----

- (void)padEditBegan:(NSSet<UITouch *> *)ts {
    for (UITouch *t in ts) {
        CGPoint p = [t locationInView:self];
        int c = [self padEditControlAtPoint:p];
        if (c >= 0) {
            [self padEditSelect:c];
            _padEditTouch = t;
            _padEditGrab = p;
            _padEditStart = [self padEditCenterOf:c];
        } else {
            [self padEditSelect:-1];
        }
        break;   // one control at a time
    }
}

- (void)padEditMoved:(NSSet<UITouch *> *)ts {
    if (!_padEditTouch || ![ts containsObject:_padEditTouch]) return;
    if (_padEditSel < 0 || _padEditSel >= DM_PAD_EDIT_N) return;
    CGPoint p = [_padEditTouch locationInView:self];
    CGPoint want = CGPointMake(_padEditStart.x + (p.x - _padEditGrab.x), _padEditStart.y + (p.y - _padEditGrab.y));
    CGFloat r = [self padEditRadiusOf:_padEditSel];
    CGRect b = self.bounds;
    want.x = fmin(fmax(want.x, r), CGRectGetMaxX(b) - r);
    want.y = fmin(fmax(want.y, r), CGRectGetMaxY(b) - r);
    CGPoint now = [self padEditCenterOf:_padEditSel];
    CGPoint d = CGPointMake(want.x - now.x, want.y - now.y);
    if (fabs(d.x) < 0.5 && fabs(d.y) < 0.5) return;
    [[self padEditState] moveControl:_padEditSel by:d];
    [self padEditGeometryChanged];
    [self padEditChrome];
}

- (void)padEditEnded:(NSSet<UITouch *> *)ts {
    if (_padEditTouch && [ts containsObject:_padEditTouch]) _padEditTouch = nil;
    [[self padEditState] save];
    [self padEditSyncCard];
}

// The layout changed under the editor (2D to 3D, a split): keep the cards and the selection honest.
- (void)padEditLayoutChanged {
    if (!_padEditing) { [self padEditLayoutMacros]; return; }
    [self padEditSelect:-1];
    [self padEditPlaceCard];
    _padScrim.frame = self.layer.bounds;
    [self padEditLayoutMacros];
    [self padEditChrome];
}

- (void)padEditReset {   // a physical controller took over or the view was reset: nothing stays held
    _padMacroLatched = 0;
    _padMacroShow = 0;
    [self padEditStopTurbo];
    _padEditTouch = nil;
}
