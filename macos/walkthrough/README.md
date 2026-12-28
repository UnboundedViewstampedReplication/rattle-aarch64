# A first function in Bit loom

[Watch the captioned walkthrough](https://parasxos.github.io/rattle-arm64/bit-loom.mp4)
or [run the example](https://parasxos.github.io/rattle-arm64/#demo). The video
shows how to read the bit grid, edit a wrapping operation and export a module.
It illustrates the WebAssembly subset. It does not show the native compiler.

The renderer compiles both example functions in Node.js and uses their actual
outputs for all 64 rows. It creates an illustrated animation with no audio.
Rebuild with Python 3, Node.js, rsvg-convert and FFmpeg with libx264.

```sh
python3 -B macos/walkthrough/render.py bit-loom.mp4
ffprobe -v error -show_streams bit-loom.mp4
```

The published MP4 has 1280 by 720 pixels and runs for 51.56 seconds. Its
SHA-256 is `6304c8784c9c382f368f44fbe880c8af11ff92c2e0477f6a980acaabbf6335f6`.
Local fonts and encoder versions affect the output bytes.
