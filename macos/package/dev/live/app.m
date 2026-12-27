// SPDX-License-Identifier: Apache-2.0
#import <Cocoa/Cocoa.h>

@interface ScoreView : NSObject <NSWindowDelegate>
@property NSTextView *code;
@property NSTextField *score;
@property NSTextField *caption;
@property NSDictionary *event;
@property NSArray<NSString *> *arguments;
@end

@implementation ScoreView
- (BOOL)windowShouldClose:(NSWindow *)sender {
    [NSApp terminate:nil];
    return YES;
}

- (void)fail:(NSString *)message {
    self.event = nil;
    self.score.stringValue = @"Score unavailable";
    self.caption.stringValue = message;
    self.code.string = @"";
}

- (void)click:(NSButton *)button {
    NSTask *task = [[NSTask alloc] init];
    task.executableURL = [NSURL fileURLWithPath:self.arguments[1]];
    task.arguments = @[@"-IB", self.arguments[2], self.arguments[3], button.identifier];
    NSPipe *stream = [NSPipe pipe];
    task.standardOutput = stream;
    task.standardError = stream;
    NSError *error = nil;
    if (![task launchAndReturnError:&error]) {
        [self fail:error.localizedDescription];
        return;
    }
    NSData *data = [stream.fileHandleForReading readDataToEndOfFile];
    [task waitUntilExit];
    if (task.terminationStatus != 0) {
        [self fail:[[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding]];
        return;
    }
    NSDictionary *response = [NSJSONSerialization JSONObjectWithData:data options:0 error:&error];
    if (![response isKindOfClass:NSDictionary.class] ||
        ![response[@"action"] isEqual:button.identifier]) {
        [self fail:@"Invalid score keeper response"];
        return;
    }
    self.code.string = response[@"text"];
    NSString *expected = response[@"selection"];
    NSRange range = NSMakeRange([response[@"offset"] unsignedIntegerValue], expected.length);
    if (NSMaxRange(range) > self.code.string.length ||
        ![[self.code.string substringWithRange:range] isEqualToString:expected]) {
        [self fail:@"Cannot locate this action in the active source"];
        return;
    }
    id score = response[@"state"];
    if ([score isKindOfClass:NSArray.class]) score = [score firstObject];
    self.score.stringValue = [NSString stringWithFormat:@"Score   %@", score];
    self.caption.stringValue = [NSString stringWithFormat:@"%@   •   main   •   line %@   •   revision %@",
                                [response[@"source"] lastPathComponent], response[@"line"], response[@"version"]];
    [self.code.window makeFirstResponder:self.code];
    [self.code setSelectedRange:range];
    [self.code scrollRangeToVisible:range];
    self.event = response;
}
@end

int main(int argc, const char *argv[] __attribute__((unused))) {
    @autoreleasepool {
        if (argc != 5) return 2;
        NSApplication *app = [NSApplication sharedApplication];
        ScoreView *view = [ScoreView new];
        view.arguments = NSProcessInfo.processInfo.arguments;
        NSString *check = view.arguments[4];
        if (!check.length) [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        __attribute__((objc_precise_lifetime)) NSWindow *window = [[NSWindow alloc]
            initWithContentRect:NSMakeRect(0, 0, 780, 650)
            styleMask:(NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                       NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable)
            backing:NSBackingStoreBuffered defer:NO];
        window.title = @"Rattle Live";
        window.minSize = NSMakeSize(650, 400);
        window.delegate = view;
        NSView *body = window.contentView;
        view.score = [NSTextField labelWithString:@"Score"];
        view.score.font = [NSFont monospacedDigitSystemFontOfSize:28 weight:NSFontWeightSemibold];
        view.score.frame = NSMakeRect(24, 589, 300, 40);
        view.score.autoresizingMask = NSViewMinYMargin;
        [body addSubview:view.score];
        view.caption = [NSTextField labelWithString:@""];
        view.caption.frame = NSMakeRect(24, 548, 732, 39);
        view.caption.autoresizingMask = NSViewMinYMargin | NSViewWidthSizable;
        [body addSubview:view.caption];
        NSScrollView *scroll = [[NSScrollView alloc] initWithFrame:NSMakeRect(24, 24, 732, 522)];
        scroll.hasVerticalScroller = YES;
        scroll.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        view.code = [[NSTextView alloc] initWithFrame:scroll.contentView.bounds];
        view.code.editable = NO;
        view.code.selectable = YES;
        view.code.font = [NSFont monospacedSystemFontOfSize:14 weight:NSFontWeightRegular];
        view.code.textContainerInset = NSMakeSize(12, 12);
        view.code.autoresizingMask = NSViewWidthSizable;
        view.code.textContainer.widthTracksTextView = YES;
        scroll.documentView = view.code;
        [body addSubview:scroll];
        NSMutableDictionary *buttons = [NSMutableDictionary dictionary];
        CGFloat x = 355;
        for (NSString *name in @[@"Win", @"Lose", @"Reset", @"Source"]) {
            NSButton *btn = [NSButton buttonWithTitle:name target:view action:@selector(click:)];
            btn.identifier = name.lowercaseString;
            btn.frame = NSMakeRect(x, 594, 96, 33);
            btn.autoresizingMask = NSViewMinYMargin | NSViewMinXMargin;
            [body addSubview:btn];
            buttons[btn.identifier] = btn;
            x += 103;
        }
        // Keep the delegate and action target alive throughout the application loop.
        __attribute__((objc_precise_lifetime)) ScoreView *owner = view;
        [buttons[check.length ? check : @"source"] performClick:nil];
        if (check.length) {
            if (!owner.event) {
                fprintf(stderr, "%s\n", owner.caption.stringValue.UTF8String);
                return 1;
            }
            NSMutableDictionary *out = [owner.event mutableCopy];
            [out removeObjectForKey:@"text"];
            out[@"selected"] = [owner.code.string substringWithRange:owner.code.selectedRange];
            out[@"score_label"] = owner.score.stringValue;
            NSData *data = [NSJSONSerialization dataWithJSONObject:out options:0 error:nil];
            if (!data) return 1;
            fwrite(data.bytes, 1, data.length, stdout);
            putchar('\n');
            return 0;
        }
        [window center];
        [window makeKeyAndOrderFront:nil];
        [app activate];
        [app run];
    }
    return 0;
}
