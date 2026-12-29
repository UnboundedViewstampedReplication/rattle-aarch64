# A statement, and what it unfolds to

A theorem can read the same and say less, when a definition under one of its names changes.
[fingerprint.py](fingerprint.py) keeps two fingerprints of an exported theorem: of its statement, and
of each definition that the statement mentions, directly or not. What only the proof uses is left
out, so an edit there, or anywhere the statement does not reach, changes nothing. Both come from
`antt-core --hashes` on the terms that the replay in [../cat](../cat/README.md) checks, which writes
them to `hashes.out` among its outputs; no proof is run for this.

    python3 fingerprint.py check replay_o3 PATH/hashes.out
    python3 fingerprint.py accept replay_o3 PATH/hashes.out --commit COMMIT --reason "why the change is right"

`check` fails on any difference from the record and names each definition that changed, appeared or
went. Only `accept` writes a record, `NAME.txt`, with the reason and the commit that the listing was
made from. A record is a head (theorem, the statement's hash, axioms, one SHA-256 over the whole
listing, commit, reviews) and a line for each definition with the first 12 digits of its hashes: the
SHA-256 decides, the short hashes name what changed. What the tool does is tested on a small
library, in a second, by `ANTT_CORE=PATH python3 test_fingerprint.py`.

Recorded are the three driver replays (`replay_baseline`, `replay_quick`, `replay_o3`) and the four
Mac theorems (`replay_mac_follows_built`, `replay_mac_fair_built`, `replay_mac_io_follows`,
`replay_mac_declared`). The Mac ones rest on trusted text that changes often: after such a change
`check` refuses until someone has read what differs and accepted it. The Mac records were made from
c6b14bef2 and the three driver records from 31b8ce8fc.

Limits:

- A fingerprint says that something differs, not whether the theorem now says less.
- A definition that an unrelated edit renames, such as by another number of its piece of the crate,
  shows as one gone and one new, and needs a review.
- A record can be edited by hand; its history in the repository is what shows that.
