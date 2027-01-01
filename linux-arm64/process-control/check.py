"""Children started, replaced and waited for from a Rattle program, against the same program in C."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common import LEVELS, Kit, differences, fail, must, run  # noqa: E402

# A wait status is the exit code times 256, or the number of the signal that ended the child.
EXPECTED = """\
child wrote 32 bytes
child finds the private descriptor: -1, error 9
descriptors: same child true, status 0x0a00
parent read 32: through the inherited descriptor
argument 1: 0 bytes []
argument 2: 9 bytes [two words]
argument 3: 10 bytes [λόγος]
argument 4: 2 bytes [-n]
argument 5: 3 bytes [a=b]
arguments: same child true, status 0x0b00
variable [ONE] = [1]
variable [EMPTY] = []
variable [SPACE] = [a b]
variable [EQUALS] = [x=y]
HOME present: false
environment: same child true, status 0x0c00
missing: execve returned, error 2
missing: same child true, status 0x7f00
not executable: execve returned, error 13
not executable: same child true, status 0x7e00
SIGTERM: same child true, status 0x000f
SIGKILL: same child true, status 0x0009
exit 259: same child true, status 0x0300
exit 255: same child true, status 0xff00
exit 0: same child true, status 0x0000
exit 7: same child true, status 0x0700
running child, not waiting: 0
released: same child true, status 0x0500
any child 0: status 0x0100
any child 1: status 0x0200
any child 2: status 0x0300
any child 3: status 0x000f
no child left: -1, error 10
not our child: -1, error 10
"""


def transcript(program):
    code, out, err = run([program], env={"HOME": "/nowhere"}, timeout=60)
    if code or err:
        fail(f"{program.name} ended with {code}: {err[:500]}")
    return out


def main():
    kit = Kit(__doc__)
    reference = kit.work / "reference"
    must([kit.cc, "-O2", "-Wall", HERE / "reference.c", "-o", reference])
    wrong = differences(EXPECTED, transcript(reference))
    if wrong:
        fail("the C program: " + wrong)
    print(f"C reference: {len(EXPECTED.splitlines())} lines as expected")
    for level in LEVELS:
        program = kit.build(HERE / "process.rt", level, "process")
        wrong = differences(EXPECTED, transcript(program))
        if wrong:
            fail(f"{level}: {wrong}")
        print(f"Rattle {level}: the same lines")

    # Negative control: with the second pipe left open across execve, the child has to find it.
    text = (HERE / "process.rt").read_text()
    old = "const PRIVATE: c_int = 0o2000000;"
    if text.count(old) != 1:
        fail("the control's line is gone")
    planted = kit.work / "planted.rt"
    planted.write_text(text.replace(old, "const PRIVATE: c_int = 0;"))
    wrong = differences(EXPECTED, transcript(kit.build(planted, "dev", "planted")))
    if not wrong or "private descriptor" not in wrong:
        fail(f"the control was not refused for its reason: {wrong}")
    print("control refused:", wrong)
    print("PASS")


if __name__ == "__main__":
    main()
