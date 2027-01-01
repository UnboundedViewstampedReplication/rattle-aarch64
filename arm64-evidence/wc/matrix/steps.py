# SPDX-License-Identifier: Apache-2.0
"""Emit Steps.antt for the 34 recorded WC12 inputs and one hand-derived edge."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import runpy

WC = Path(__file__).resolve().parents[1]
model = runpy.run_path(str(WC / "oracle/model.py"))


def main():
    before = model["rows"](WC / "records/before.txt")
    after = model["rows"](WC / "records/after.txt")
    if len(before) != 34 or len(after) != 34:
        raise SystemExit("expected 34 paired hardware samples")

    # SUB X0, X1, #37 with X1 = 0 wraps to 2^64 - 37. PC advances
    # by four and NZCV is preserved because the S bit is clear.
    word = 0xD1009420
    rest = (0, 2, 3, 0x2000, 5, 0x1040, 13, 11, 22, 33, 44)
    before.append(("subi", word, (0x1000, 42, *rest)))
    after.append(("subi", word, (0x1004, 2**64 - 37, *rest)))

    cases = StringIO()
    with redirect_stdout(cases):
        model["generate"](before, after)
    print("""-- SPDX-License-Identifier: Apache-2.0
-- Steps 1 to 34 use recorded hardware rows. Step 35 checks SUB underflow by hand.
from A64.Step use run_word
from RattleMiniProof.Model use start, observed
from std.List use [], ◌∷◌
from std.Option use some
from std.Path use refl, ◌≡◌""")
    print(cases.getvalue().replace("case_", "step_"), end="")


if __name__ == "__main__":
    main()
