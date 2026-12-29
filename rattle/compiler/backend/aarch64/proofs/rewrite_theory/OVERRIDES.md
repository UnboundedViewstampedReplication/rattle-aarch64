# What differs from `build/theory`

- `lemmas/{Declaring,Joining}.antt`: take that the passes keep the program plain, which AArch64's theorem asks for.
- `lemmas/Declaring.antt` also has `stands_for_original`: the new program with its copies declared may stand in
  for the program that the optimizer was given, for a theorem of a loader that isn't Linux's.
