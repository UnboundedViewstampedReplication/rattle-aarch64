# Contracts that differ from the first AArch64 text

| File | What differs |
|---|---|
| `src/finish.rt` `aim` | `opens`: `Appends old.words new.words Nothing`, in the place of an unchanged `code`. It says no less to `lay_out`, and `new_label` gives it. |
| `src/finish.rt` `drop_jumps`, `specs/Straight.antt` `short` | An unconditional jump to its own next place is left out. `Laid` needs it for a jump that `Routes::find` turns. |
