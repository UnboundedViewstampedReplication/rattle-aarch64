# SPDX-License-Identifier: Apache-2.0
"""Exercise transport identities and the driver's record checks without a compiler."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), os.environ.get('RATTLE_HOST_PY', str(HERE.parent / 'macos/package/dev/host'))]
import cache
import proof_cache as pc


class Transport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_identity(self):
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        (self.root / 'user.crates').write_text('helper')
        source = self.root / 'helper.rt'
        source.write_text('a')
        def key(sdk='26', version='0.4.2', mode='checked', arch='arm64'):
            return cache.keys(self.root, 'user.crates', version, mode, sdk, arch)
        old = key()
        source.write_text('b')
        self.assertNotEqual(old[1], key()[1])
        self.assertEqual(old[0], key()[0])
        self.assertNotEqual(old[0], key('27')[0])
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp).resolve() / 'checkout'
            shutil.copytree(self.root, other)
            self.assertNotEqual(key()[0], cache.keys(
                other, 'user.crates', '0.4.2', 'checked', '26', 'arm64')[0])
        for overrides in [dict(mode='unproved'), dict(version='0.4.1'), dict(arch='x86_64')]:
            with self.assertRaises(ValueError):
                key(**overrides)

    def test_report(self):
        (self.root / 'record').write_bytes(b'abc')
        logs = ('Proof cache hit os proved by packing\nProof cache hit logic checked by ci\n'
                'Proof cache hit helper proved by ci\nProof cache miss app\n')
        self.assertEqual(cache.stats(self.root, logs), (['helper'], 3))
        (self.root / 'link').symlink_to('record')
        with self.assertRaises(ValueError):
            cache.stats(self.root, logs)

    def test_job_restore(self):
        share = self.root / 'share'
        compiler = self.root / 'rattle-host'
        for path in [share / 'logic/hashes', share / 'host/Lib.antt',
                     compiler, self.root / 'antt-core']:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'fixture')
        def trial(job, content):
            root, work = self.root / f'proofs{job}', self.root / f'work{job}'
            work.mkdir()
            if job == 1:
                root.mkdir(mode=0o700)
            else:
                shutil.copytree(self.root / f'proofs{job - 1}', root)
            store = pc.Cache(root, compiler, share, work, run=f'job{job}')
            ran = []
            for name, deps in [('helper', []), ('sibling', []), ('caller', ['helper'])]:
                source = name + '.rt'
                (work / source).write_text(content if name == 'helper' else name)
                def build(commands):
                    ran.append(name)
                    for suffix in pc.SUFFIXES:
                        (work / f'{name}.{suffix}').write_bytes(b'fixture')
                store.dependency(name, source, deps,
                                 [['rattle', '--library-crates', 'helper,sibling,caller']],
                                 None, build)
            store.publish()
            return ran, sorted(store.reused)
        # Stand in for compiler input lists, leaving digest and record validation intact.
        with patch.object(pc, 'tracked', lambda path, pins: ({path.stem + '.rt'}, set())):
            self.assertEqual(trial(1, 'a'), (['helper', 'sibling', 'caller'], []))
            self.assertEqual(trial(2, 'a'), ([], ['caller', 'helper', 'sibling']))
            self.assertEqual(trial(3, 'b'), (['helper', 'caller'], ['sibling']))
            # Each independent store contains a damaged sibling. A valid
            # copy of the other dependencies should still be used.
            def sibling(job):
                return next((self.root / f'proofs{job}').glob('*/sibling.theorem'))
            sibling(3).write_bytes(b'changed')
            self.assertEqual(trial(4, 'b'), (['sibling'], ['caller', 'helper']))
            sibling(4).unlink()
            self.assertEqual(trial(5, 'b'), (['sibling'], ['caller', 'helper']))


if __name__ == '__main__':
    unittest.main()
