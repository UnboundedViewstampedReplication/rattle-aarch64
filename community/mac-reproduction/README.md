# Check the Mac 0.4.2 build inputs

Run this in a clone containing the release tag. The checker works from Git
objects, so your current branch can be ahead of the release.

```sh
python3 -IB community/mac-reproduction/check.py
```

[The manifest](0.4.2.json) identifies the compiler, Darwin runtime, AnTT,
Mac tools, x86 model, Cargo lock and [release recipe](https://github.com/parasxos/rattle-arm64/blob/5682cfff3f6e0c4182c35f7bc048be98712c1c17/macos/package/dev/build_release.py).
The command compares recorded identities. It neither downloads dependencies
nor executes the tagged Python file.

* Add `--inputs /path/to/inputs` to check the actual files. Under that
  directory put the seed kit as `kit`, generated sources as `bundle`,
  the AnTT archive and shims as `antt`, the vendored crates as `vendor`
  and dependency notices as `notices`. The two compilers are seeds, not
  the new release outputs. The bundle pin covers its SHA256SUMS file.
  Source materialisation and file validation still belong to the builder.
* Add `--host` on Apple Silicon to require the Xcode and SDK builds of the
  [January trial](../mac-comparison/pins.json) and the Rust tool versions
  required by the tagged [host build](https://github.com/parasxos/rattle-arm64/blob/5682cfff3f6e0c4182c35f7bc048be98712c1c17/macos/package/dev/host/compile.py).
  The trial specifies a candidate environment for another build.
  The release builder's Xcode and SDK identities remain unknown.

For an actual rebuild, use a separate full, clean checkout of `v0.4.2`
on macOS 26 or newer. The recipe also relies on the local Python,
Apple build and signing tools, Darwin LLD and Rust binaries. Their exact
executable hashes remain unpinned. The checker cannot establish seed
provenance, rebuild the CLI or establish library or executable equality.
