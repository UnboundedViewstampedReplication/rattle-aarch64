# SPDX-License-Identifier: Apache-2.0
# The negatives that the two kernels name differently, each with its one fault repaired: (fixture, text, repair).
# Both kernels have to reject the file and accept the repaired one, so each rejects it for that fault.
# In the two systems of types the body also has one binder more than the type, which the repair gives the type.
TAKES_A_COFIBRATION = ("(f : A → A)", "(f : 𝔽 → A)")
AT_THE_BOX = "hcom 0 j (Type 0) [] Two"
REPAIRS = [
    ("cubical/ACofibrationVariableWhereATermIsWanted", *TAKES_A_COFIBRATION),
    ("cubical/ACofibrationWhereATermIsWanted", *TAKES_A_COFIBRATION),
    ("cubical/ALineThatIsATypeAtItsEndsAlone", "p @ i) → f 0", "Type 0) → f 0"),
    ("cubical/HcomAtATermThatIsNoType", "hcom 0 1 a []", "hcom 0 1 A []"),
    ("cubical/SystemOfTypesOneSort", "i = 1 ↦ Type 0] | ⊤ ↦ A]) → A\n",
     "i = 1 ↦ A] | ⊤ ↦ A]) → A → A\n"),
    ("cubical/SystemOfTypesUniverses", "i = 0 ↦ Type 0]) → A\n", "i = 0 ↦ A]) → A → A\n"),
    ("cubical/SystemOfTypesWhoseDisjointFacesDifferInSort", "i = 1 ↦ Sub A [⊤ ↦ a]", "i = 1 ↦ A"),
    ("hits/DeadTubeInFieldTypeLive", "{})) x) → D", "{})) 0) → D"),
    ("indexed-families/ATcoeAlongASortShortOfItsParameters", "(z. Vec)", "(z. Vec A)"),
    ("indexed-families/TcoeLineAppliedToTheFirstOfItsTwoIndices", "(z. Rel (A z) (coe 0 z (w. A w) a))",
     "(z. Rel (A z))"),
    ("indexed-families/TcoeLineFullyApplied", "(z. Vec (A z) zero)", "(z. Vec (A z))"),
    ("theory/J4AnArgumentThatIsNoCofibration", "(g : 𝔽 → A)", "(g : A → A)"),
    ("universe/ABoxAtACompositeTypeOfOtherEnds", "box 0 k Two", "box 0 j Two"),
    ("universe/ABoxOfWhichAFaceHoldsAgainstNoCompositeType", "bad : (j : 𝕀) → One", "bad : (j : 𝕀) → Two"),
    ("universe/ABoxOfWhichAFaceHoldsOnACompositeTypeAgainstOneOfOtherEnds", "→ hcom 0 k", "→ hcom 0 j"),
    ("universe/ABoxWhoseEndsMeetAtAnotherType", "bad : One\n", "bad : Two\n"),
    ("universe/ABoxWhoseEndsMeetOnACompositeType", "→ One", f"→ {AT_THE_BOX}"),
    ("universe/AnOpenBoxAtNoCompositeType", "bad : (j : 𝕀) → One", f"bad : (j : 𝕀) → {AT_THE_BOX}"),
]
