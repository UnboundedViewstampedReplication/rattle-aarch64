# A first function in Bit Loom

[Watch the captioned walkthrough](https://parasxos.github.io/rattle-arm64/bit-loom.mp4)
or [run the example](https://parasxos.github.io/rattle-arm64/#demo). The video
shows how to read the bit grid, edit a wrapping operation and export a module.
It illustrates the WebAssembly subset. It does not show the native compiler.

## Walkthrough in words

The film shows 64 results. Each row represents one input from 0 to 63.
Bit 31 is at the left. On the selected row, dark squares are ones.

* **Folds** returns 4,128,831 for 42. The same 16 bits appear twice.
* Follow the highlight down to input 10. The result is 983,055.
* Return to 42 and choose **Weave**. The two halves now differ.
  **Compile and run** gives 4,111,693,578 in a 54-byte module.
* **Save .wasm** downloads the module as `pattern.wasm`.

The film is an illustration. The [live editor](https://parasxos.github.io/rattle-arm64/#demo)
uses the same functions with a different layout.

## Share a row

[Download the GIF](https://parasxos.github.io/rattle-arm64/bit-loom.gif) or [use the still image](https://parasxos.github.io/rattle-arm64/bit-loom.png).
Each view shows rows 39 to 45. Read row 42 across the middle, from bit 31
to bit 0. The GIF plays once in 4.8 seconds and ends on the still.

| Function | Input | Result |
| --- | ---: | ---: |
| Folds | 42 | 4,128,831 |
| Stairs | 42 | 2,795,520 |
| Weave | 42 | 4,111,693,578 |

To embed the still in a README, paste this Markdown.

```md
[![Bit Loom shows the 32 bits of Weave for input 42.](https://parasxos.github.io/rattle-arm64/bit-loom.png)](https://parasxos.github.io/rattle-arm64/#demo)
```

For the animation, change `bit-loom.png` to `bit-loom.gif` and describe the
three functions switching at input 42.

## Reproduce the media

Run `python3 -B cards.py` here with Playwright and its Chromium browser to
render 1200 by 630 link previews from the meetup, scorekeeper and proof pages.
The images go in `../web`. To regenerate the smaller homepage WebPs, use
`cwebp -q 90 -m 6 -resize 480 480 rattle.webp -o rattle-480.webp` in
`../web`, then repeat with 800 in place of 480.

For the [foldable A4 question](https://parasxos.github.io/rattle-arm64/which-seven.pdf),
use Python 3 with Playwright, its Chromium browser and ReportLab.
Run `python3 -B handout.py` from this folder to render [the print layout](handout.html)
and replace `../web/which-seven.pdf`. Fold the bottom half behind the top
half before showing the question.

From this directory, `node strip.js` regenerates both the GIF and the PNG
using [the browser compiler](../web/compiler.js), the page's actual
presets, `rsvg-convert` and FFmpeg. It replaces both files in `macos/web`.

The renderer compiles both example functions in Node.js and uses their actual
outputs for all 64 rows. It creates an illustrated animation with no audio.
To rebuild the film from the repository root, use Python 3, Node.js,
`rsvg-convert` and FFmpeg with libx264.

```sh
python3 -B macos/walkthrough/render.py bit-loom.mp4
ffprobe -v error -show_streams bit-loom.mp4
```

The published MP4 has 1280 by 720 pixels and runs for 51.56 seconds. Its
SHA-256 is `6304c8784c9c382f368f44fbe880c8af11ff92c2e0477f6a980acaabbf6335f6`.
Local fonts and encoder versions affect the output bytes.
