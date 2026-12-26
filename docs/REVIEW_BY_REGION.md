# Reviewing a large network, one region per reviewer

For networks of thousands of segments. The box is split into regions (R1 to R8 for a cube split in two along each side), and
each region has one reviewer, a person or an agent. Everybody corrects the same graph, so nothing is joined afterwards.

## Once, before the review

```bash
python tools/review.py cases/MyNet spots            # after steps 03 to 12
python tools/review.py cases/MyNet show --region 1  # close-ups; one command per region
python tools/review.py cases/MyNet sweep 1          # the region in 50 um slabs
```

Step 09 can take an hour on a large network and hardly moves a line, so the review can start during it: `spots --early` lists
everything but the kinds bend, loop, close and opening, and draws the lines as they go into step 09 (small kinks in them are not
a fault). After step 10, `spots --add` puts those four kinds behind the list; the numbers of the other spots stay.

## The surface first

The pial vessels are the widest ones and carry the inflow and the outflow of the whole block, so start there, vein by vein, before
the list. In a fixed brain they lie pressed flat, 60 to 100 um wide and 15 to 30 um thick. In the model each is **one** tube with
the area of the flat cross-section. It is therefore narrower than the vein seen from above and thicker than it seen from the side,
and that is right. Wrong is: two or more lines side by side in one vein, rungs between them, a line that wanders from edge to
edge, a tube that changes its diameter from piece to piece without a branch, a vein that stops or gets thin where the image goes
on. Repair the whole vein at once: `delete` the extra lines and rungs, `trace` the one line along its middle, and let each side
branch join it. The regions with the surface are the ones whose spots of the kinds split and flat lie near the pia.

## What a reviewer does with region K

1. Look at the sweep pictures first (left the image, right the same with the model). Look for vessels of the image without a
   line, lines where the image is dark, two vessels joined that only cross, and capillaries joined to a big vessel they
   only pass. Use `python tools/review.py CASE at X Y Z` for a closer look at a place.
2. Go through the spots of the region in the order of the list. For each: the image is the reference, not the truth; the
   [lab rules](../AGENTS.md#lab-rules) decide. A vessel may be left out or moved a little when the rules ask for it, but no
   vessel may end inside the box.
3. Write each verdict to `work/review/verdicts_rK.json`: `ok` (right as it is), `fixed` (there is an edit), or `ask` (the image
   allows both and it matters for the flow: a vessel over 8 um, or the only supply of a branch). Keep `ask` rare. A note says
   in one sentence what the image shows.
4. Write corrections to `edits/3K_review_rK.json`, `{"frame": "model", "edits": [...]}`, in the operations of
   `pipeline/edits.py`. Put the spot id in `why`. The smallest change that fixes the cause.

| Spot | Usual correction |
| --- | --- |
| split | Two lines in one vein: keep the one in the middle, `delete` the other and the rungs. Two vessels with a dark gap: `ok` |
| flat | The tube has far less than the area of the vein. Usually a second line beside it, or a wrong link; else `ok` with the two numbers |
| lost | The image shows where it goes on: `trace` from its end to the vessel it reaches. It fades out: `ok`, it stays out |
| missed | A vessel: `trace` it, both ends on the network or at a face. A blob or glow: `ok` |
| off | A joined gap that the image does not support: `delete` it, when no vessel loses its only way on. A wide vessel led out through a thin branch: `cut` the wrong link |
| stuck, past, junction | Which vessels run straight on, at which depth? `uncross` or `dissolve`; a real branching stays |
| bend, close | A wrong path nearby in most cases: `cut` and `trace` the real one. Otherwise `ok` with the number |
| along | Two lines in one vessel: `delete` or `cut` the thin one. A real neighbour in the image: `trace` it on its own path |
| loop | `delete` the link that is not in the image |

Do not: change files of another region, edit outputs in `work/` or `model/`, run pipeline steps, or correct a place more
than 15 um inside another region (tell its reviewer in the note instead).

## After the review

`python pipeline/run.py CASE --from 03` applies all files in the order of their numbers. Read `failed_edits` in the log of step
03, run `spots` again, and look at every `fixed` place once more. Collect the `ask` spots as views for the human.
