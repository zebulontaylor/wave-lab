# Same FAST budget, different gates

All **128** random placements failed the overlap guard on at least
588 of 10,240 words. The arithmetic mask cleared every guard with the
same number of active pins at each level. These are [fitted TT replay](README.md)
results at a 1,000 ps launch interval, with nominal source and FAST times.

For each seed from 0 through 127, Python's `Random(seed)` selects gates
uniformly without replacement within each level. The count equals that
level's number of arithmetic gates. The masks therefore all have 238
active pins. Every replay uses the same reserved stream from the main
study. The earlier seed 471 and the two deliberate placements are
separate controls.

| Placement | Rejected words | Worst overlap slack (ps) | Attempted output span (ps) | Within-word p95 (ps) |
| --- | ---: | ---: | ---: | ---: |
| Arithmetic | 0 | +38.28 | 52.02 | 38.70 |
| Arithmetic with 464 and 466 swapped | 0 | +29.60 | 52.02 | 38.70 |
| Seed 471 | 1,453 | −41.20 | 153.51 | 121.45 |
| Random minimum | 588 | −193.40 | 132.74 | 94.43 |
| Random median | 4,167.5 | −99.30 | 224.91 | 158.14 |
| Random maximum | 8,173 | −37.30 | 307.77 | 198.47 |

Each column summarizes the 128 masks independently. A rejected word
fails at least one guard. Every rejected word here violates overlap.
The **attempted span** includes all modeled output arrivals. After a
guard failure, the replay still computes candidate pulse widths and
arrivals. Their physical outcome is unknown. The 40 ps skew correction
also clips on every random mask. No lookup falls outside the measured
phase range. Of the 128 masks, 47 have no word that clears every guard
without clipping. The [placement table](permutations.csv) leaves
`clean_span_ps` empty for those masks. The other 81 have between 1 and
208 such words, so their clean spans describe different subsets.

## Skew between the two branches

The final XOR, node 474, has the smallest overlap slack in 67 of 128
random placements. It combines XOR 464 with buffer 466. For each net
\(v\), count the largest number of grounded gates on any path from an
input to \(v\), including \(v\) itself. Call this count \(G(v)\). The signed
difference \(G(464)-G(466)\) measures how unevenly the two branches
receive assistance. It ignores cell delays, the input pattern and which
pair enables each majority.

| Signed difference | Masks | Worst join at 474 | Median rejected words | Median attempted span (ps) |
| --- | ---: | ---: | ---: | ---: |
| Negative | 93 | 61 | 4,713 | 229.74 |
| Zero or positive | 35 | 6 | 3,168 | 209.67 |

A negative difference means the buffer branch has a longer grounded
path. Its pulse can arrive after the XOR pulse has begun to fall. Across
the random masks the rank correlation with rejected words is −0.55.
It is −0.54 on seeds 0–63 and −0.55 on 64–127. The largest unsigned
difference across all XORs correlates only +0.23 with rejections.

This signed comparison is exploratory. We selected node 474 after
seeing where the failures concentrated. The two seed halves check
consistency within this sample. The deliberate swap also shows why the
score cannot predict an individual design. Starting from arithmetic,
ground 464 and assist 466. The signed difference increases from 2 to
4, but the worst slack drops by 8.68 ps and clipping rises from 24 to
468 events.

## Short witness and reproduction

The [eight-word table](permutations.witness.csv) covers seeds 0–7 and
471 separately from the reserved stream. It records the first failed
guard in level order, all failed nodes and the worst join for each
word. Every burst has at least one overlap rejection. Seed 471 rejects
launch 0 at majority 453. Seed 6 rejects launches 2, 5 and 6 at XOR 474.

From `wave-lab`, use Python 3.10+ and NumPy with the sibling checkouts.
The [script](permutations.py) regenerates both tables in a fresh build
directory and checks them byte for byte.

```sh
python3 -B -m unittest discover -s reports/dispersion/tree_replay -p test_permutations.py
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -B reports/dispersion/tree_replay/permutations.py --check
```
