# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# names.py: run in rattle/: the renaming of flat.py alone, for a run over a tree that is ready.
import os, re
CRATE = dict(A64='a64_model', A64Native='a64_native', A64Processor='a64_processor', A64Small='a64_small', VirtualTheory='virtual_theory', X86='a64_linux_chip', X86User='a64_linux_user')
k2 = 0
for b in ('bootstrap/backend/src', 'bootstrap/proof/src'):
    for d, _, fs in os.walk(b):
        for f in fs:
            q = os.path.join(d, f); s = t = open(q).read()
            for lib, crate in CRATE.items(): t = re.sub(r'(?m)(^|[^A-Za-z0-9_.])%s\.(?=[A-Z])' % lib, r'\1Rattle.%s.specs.' % crate, t)
            if t != s: open(q, 'w').write(t); k2 += 1
