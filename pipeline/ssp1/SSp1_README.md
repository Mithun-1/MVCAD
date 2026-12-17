# SSp1: Kim lab somatosensory cortex network, 1 x 1 x 1 mm (work in progress)

Second CFD-ready network, built like BG1-2 (`D:\Mithun_Files\Hernandez_Fig1_network\HOW_TO_BUILD_GEOMETRY.md`).
Mithun's rules there all apply. The image is a reference, not ground truth. No 1D flow or decks for now (Mithun, 17 Dec 2026).

## Source
Kim lab STPT, Wu et al. Cell Rep 2022, sample 20191212_UC_U504_C57J_FITC-fill_M_p67_optical, vessel channel ch2,
https://download.brainimagelibrary.org/82/0a/820aec4a2b25b348/20191212_UC_U504_C57J_FITC-fill_M_p67_optical/ch2/Z{slice}_ch02.tif
1 um pixels, slices 5 um apart, 10 optical slices per 50 um physical section (first slice of a section = 1401 + 10k).
Downloaded crop: slices 1404-1655, rows 1780-3459, cols 1580-3229 (`raw/crop.npy`, uint16, 1.4 GB).

## Frame
Region chosen by the coordinator: dorsolateral SSp, 1000 um cube aligned with the pia.
Image point (col,row,zum) = o + ex*(x-500) + ey*y + ez*(z-500), zum = 5*(slice-1450)+2.5,
o = (2041.9449, 2257.6169, 506.7037), ex = (0.70224310, -0.71180529, 0.01370626),
ey = (0.69818893, 0.68478914, -0.20879669), ez = (0.13923669, 0.15619559, 0.97786302). y is depth (y=0 above the pia).
Volumes in `work/` are 1000^3 arrays in the order (s, r, c) = (y, 1000-z, x) with voxel centres at +0.5, so with the
box grown 10 um on the x and z faces the model frame is X = c+10.5, Y = s+0.5, Z = 1009.5-r (same form as BG1-2).
Planned box: 1020 (x) x 1010 (y) x 1020 (z) um, y shortest; solver grid NX = NZ = 102k, NY = 101k + 1 (k = 25: 0.4 um cells).
Not settled yet.

## Done so far (scripts in `scripts/`, run from that folder, in this order)
1. `d0_download.py`: HTTP multi-range reads of whole rows, columns cut (about 2 min).
2. `d1_slices.py`, `d1b_steps.py`, `d1c_corr.py`: per-slice brightness and the xy step at every section boundary
   (phase correlation across the boundary minus the mean step inside sections). Steps are about 1 um, at most 2 um.
   Each section is moved back by its step, keeping the slow drift so the frame stays put; background sawtooth evened out (about 3%).
3. `d2_resample.py`: linear resampling to the 1 um box -> `work/vol.npy` (float16).
4. `s0_seg.py bg|norm|thr HI LO|clean`: Gaussian 1 um (`sm1.npy`), background per depth plane (100 um opening), one
   brightness level for all depths (STPT has no depth fall-off) -> `norm.npy`; hysteresis threshold 0.6 / 0.3 of that
   level (Otsu, 1.69, missed most capillaries); close, fill cavities (none), drop < 1000 um^3 -> `mask.npy`, 5.8% of volume.
   The mask is too fat along z (5 um slice spacing): never use its diameters.
5. `s1_skel.py`: distance map `edt.npy` and skeleton `skel.npy` in 80-plane slabs with 40 um margins.
6. `s2_skelgraph.py`: skeleton -> raw graph `skel_raw.pkl` (36,023 nodes, 39,405 edges, 1,084 mm).
7. `s3_graph.py --edits ../edits/empty.json --out ../work/net0.pkl`: BG1-2 clean-up (faster adjacency updates):
   10,063 nodes, 13,651 segments, 916 mm, 1,614 open ends on faces; 127 mm of dead ends were cut.
`chunks.py` has the slab helpers (labels across slabs with union-find). `view.py` = BG1-2 review viewer on this volume.
`look_vol.py`, `look_mask.py`, `try_hm.py` make check pictures in `pictures/`.

8. `bridge.py` (called from `s3_graph.py`, skip with `--nobridge`): each interior dead end is joined along the cheapest
   bright path through `norm.npy` to a vessel within 20 um ahead of it, only if the 10th percentile of the signal along
   the path is >= 0.2 (mask level 0.3, background 0.06-0.1) and the path is at most 1.6x the straight distance. Then
   `prune` removes every end still inside the box, repeatedly. Mithun's rule (17 Dec): no vessel ends inside the geometry.
   `python s3_graph.py --edits ../edits/empty.json --out ../work/net1.pkl`: 2,657 interior ends, 1,065 joined
   (path median 14 um, max 31), 51 mm of dead branches removed in 1,182 pieces.
   Result `work/net1.pkl`: 11,814 nodes, 16,311 segments, 1,006 mm, 1,634 openings, 67 separate pieces
   (one of 11,633 nodes, the rest small pieces of 2-8 openings near the faces), 16 self-loops, 311 segments under 6 um.
9. `check_ends.py NET.pkl`: fails if any vessel ends inside the box. net1: 0 interior ends.
`bridge_gallery.py OUT.png SEED` draws 12 random joins on the image (`pictures/bridges_sample.png`).
`overview.py NET.pkl OUT.png 0|2` draws the whole box, image beside graph.

## Next
- Recentre paths on the image and drop unsupported ones (BG1-2 s1/s2), missed-vessel search, review by eye with edits
  in `edits/*.json`, openings, diameters (measure.py/diam.py with directions from vessel type and topology), centerlines,
  model file, MVCAD build, checks.

## Open questions and known image issues
- Section boundaries: brightness jumps and staircase edges on the large pial vessels remain after the shift correction.
- A dark area at x 100-300, z 300-650 near the surface may be an unfilled pial vessel (gel gap). Not modelled unless seen.
- 1,614 openings is many; short vessels clipping a box edge may be dropped later.
- Solver size: a 1 mm cube at 0.4 um cells is about 16 billion cells (BG1-2: 3 billion).
