# A program with two Rattle dylibs

[test_two.py](../test_two.py) builds [shapes](shapes/shapes.rt) and
[tally](tally/tally.rt) as two dylibs, links [host.c](host.c) against both,
and moves the program with its libraries to another folder.

```sh
python3 -B macos/library/test_two.py --compiler MAC_HOSTED_RATTLE
python3 -B macos/library/test_two.py --image MY_IMAGE
```

* The program has a load command for each library, by `@rpath`, and one search
  path beside itself. Each branch calls one library, and the loader reports that
  both were loaded from the new folder. Without one of them it doesn't start.
* Each library has its own folder, since `build.py` exports every function of
  the `.rt` files beside a manifest.
* A thread of the host sets a thread local of `tally` that has a destructor, and
  the host sees what the destructor added after the thread has ended.
* The libraries are built at Quick, baseline and O3. At O3, `build` writes a
  whole program only, so each crate is written by itself and the objects are
  linked: each crate at O3, not optimised across crates. With `--image` O3 is
  not checked.
* The 0.3.2 kit's compiler writes no library. The recorded run used one hosted
  generation that the kit's compiler built from this checkout.
* The libraries are built without a proof.
