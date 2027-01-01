#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the mixed project from outside the checkout with a staged or installed Mac kit."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def check(kit):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        source = Path(shutil.copytree(HERE / 'example', work / 'our project'))
        shutil.copyfile(HERE.parent / 'package/dev/test-example/square.rt', source / 'square.rt')
        (source / 'helper.c').write_text('#ifndef SCALE\n#error Missing SCALE\n#endif\n' +
            (source / 'helper.c').read_text().replace('x * 3', 'x * SCALE'))
        # gen is reserved in the 2024 edition. Use the named Cargo dependency too.
        (source / 'local.rs').write_text((source / 'local.rs').read_text().replace(
            'values.iter().sum()', 'let gen: u32 = values.iter().sum(); gen + greeting::volume()'))
        (source / 'app.rt').write_text((source / 'app.rt').read_text().replace(
            'c_mix(7)', 'c_mix(square::square(3) as u32)'))
        manifest = source / 'app.crates'
        manifest.write_text("""helper c:helper.c cflag=-DSCALE=4
greeting rust:greeting/Cargo.toml
local rust:local.rs edition=2021 greeting
square square.rt std
app app.rt std square helper local greeting
""")
        out = work / 'app'
        cmd = [kit / 'bin/rattle-mac', 'manifest', manifest, '-o', out]
        originals = {p: p.read_bytes() for p in source.rglob('*') if p.is_file()}
        refusal = subprocess.run(cmd, cwd=work, text=True, capture_output=True)
        assert refusal.returncode == 2 and '--unproved' in refusal.stderr and not out.exists()
        subprocess.run([*cmd, '--unproved'], cwd=work, check=True, timeout=300)
        lines = subprocess.check_output([out], cwd=work, text=True).splitlines()
        assert sorted(lines) == sorted(['c 37', 'back 21', 'owned 5', 'slice 9', 'text 5',
                                        'narrow 198', 'volume 3', 'dropped 5']), lines
        assert originals == {p: p.read_bytes() for p in source.rglob('*') if p.is_file()}
        bad = work / 'bad'
        manifest.write_text(manifest.read_text().replace('edition=2021', 'edition=2030'))
        refusal = subprocess.run([*cmd[:-1], bad, '--unproved'], cwd=work, text=True, capture_output=True)
        assert refusal.returncode == 1 and 'app.crates:3' in refusal.stderr and not bad.exists()
        print('Mixed project passed, C macro, Rust 2021, named dependencies and refusal controls')


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())
