# Run the Mimesis hello demo on Apple Silicon

[Mimesis](https://github.com/Hopline-AI/mimesis/tree/448c61bc8dd87fe69bb6ed6bcfad4321f6243f0b/demo/hello)
adds two vectors and scales the sum by ten. Both the default build and
the Apple linker produced ARM64 Mach-O executables that exited 0 and matched
all 59 bytes of the [expected output](https://github.com/Hopline-AI/mimesis/blob/448c61bc8dd87fe69bb6ed6bcfad4321f6243f0b/demo/hello/hello_test.sh),
including the newline.

We used macOS 27.3, Xcode Command Line Tools and the [Homebrew kit](../../macos/package/dev/README.md)
0.4.0. All runs skipped proofs. The original [fixed crate](https://github.com/Hopline-AI/mimesis/blob/448c61bc8dd87fe69bb6ed6bcfad4321f6243f0b/engine/fixed/src/lib.rt#L9)
rejects `aarch64-linux`, the target the Mac compiler requests. Add it only
in a temporary copy. The arithmetic and `main.rt` stay unchanged.

```sh
work=$(mktemp -d)
(
  set -eu
  cd "${work:?}"
  git init -q src
  git -C src fetch -q --depth 1 https://github.com/Hopline-AI/mimesis.git \
    448c61bc8dd87fe69bb6ed6bcfad4321f6243f0b
  git -C src checkout FETCH_HEAD -- demo/hello engine/fixed/src
  cp -R src/engine/fixed/src fixed
  sed -i '' 's/targets("x86_64-linux")/targets("x86_64-linux", "aarch64-linux")/' fixed/lib.rt
  printf '%s\n' 'fixed fixed/lib.rt std' 'hello src/demo/hello/src/main.rt fixed std' > hello.crates
  printf '%s\n' 'hello from mimesis: (3, 4) + (1, 2), times 10, is (40, 60)' > want
  rattle-mac hello.crates --unproved -o hello
  ./hello > got
  cmp want got

  sed 's/^hello /hello_ffi /' hello.crates > hello_ffi.crates
  rattle-mac hello_ffi.crates --unproved --apple-link -o hello_ffi --record record.json
  ./hello_ffi > got_ffi
  cmp want got_ffi
)
```

[Upstream `hello_ffi`](https://github.com/Hopline-AI/mimesis/blob/448c61bc8dd87fe69bb6ed6bcfad4321f6243f0b/demo/hello/BUILD.bazel#L18-L55)
uses the same main with `cc_deps = []` and makes no C call. We skipped
Bazel and the join with the stripped Linux FFI image.

## Optional C call

In the same shell, move just the two final Q16.16 divisions into C.
Rattle assumes the declaration of `whole`. Returning one more from C
changed both coordinates from `(40, 60)` to `(41, 61)`.

```sh
(
  set -eu
  cd "${work:?}"
  sed -e 's@end\.x\.raw / 65536@whole(end.x.raw)@' \
      -e 's@end\.y\.raw / 65536@whole(end.y.raw)@' src/demo/hello/src/main.rt > call.rt
  printf '%s\n' 'unsafe extern "C" { safe fn whole(raw: i32) -> i32; }' >> call.rt
  sed 's@src/demo/hello/src/main.rt@call.rt@' hello_ffi.crates > call.crates
  printf '%s\n' 'int whole(int raw) { return raw / 65536; }' > whole.c
  sed 's/65536/65536 + 1/' whole.c > control.c
  sed 's/(40, 60)/(41, 61)/' want > want_control
  for obj in whole control; do
    xcrun clang -arch arm64 -mmacosx-version-min=26.0 -c "$obj.c" -o "$obj.o"
    RATTLE_OBJECTS="$PWD/$obj.o" rattle-mac call.crates --unproved --apple-link -o "$obj"
    "./$obj" > "got_$obj"
  done
  cmp want got_whole
  cmp want_control got_control
)
```
