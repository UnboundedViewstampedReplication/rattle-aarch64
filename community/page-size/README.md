# When does macOS release the page?

On an M2 Max with macOS 27.3 and Rattle ARM64 0.4.0, two 4 KiB halves
share a single 16 KiB host page. Returning the first half leaves the
page mapped. Returning the second releases it.

[punnerud raised this question on roscopeco/rattle](https://github.com/roscopeco/rattle/issues/2).
We used the two sizes from that report on our port.
[pages.rt](pages.rt) maps two halves and returns them in order.
[mapped.c](mapped.c) asks macOS which addresses this process still has
mapped. It never reads the bytes at either address.

From the repository root on Apple Silicon with [rattle-mac](../../macos/package/dev/README.md)
and the Xcode command line tools installed, run

```sh
cd community/page-size
out=$(mktemp -d)
cc -arch arm64 -mmacosx-version-min=26.0 -c mapped.c -o "$out/mapped.o"
RATTLE_OBJECTS="$out/mapped.o" rattle-mac pages.rt --unproved --apple-link -o "$out/pages"
"$out/pages"
```

```text
16384 bytes per half    11    01    00
4096 bytes per half    11    11    00
```

Read each pair as the low and high addresses. A 1 means the host maps
that address. The columns show the initial mapping, then the state after
each call to `unmap_pages`. The control uses two whole host pages, so
the first address drops out immediately. The program exits with 0 if
both rows match, 1 for a mismatch and 2 for another host page size.

The [Mac runtime](../../rattle/compiler/backend/aarch64/macos/shim.c#L242-L266)
tracks private anonymous mappings in 4 KiB units. A host mapping gives
no permission to use a returned half. This example checks the mapping
only. It runs with `--unproved` and says nothing about another port.
