# SSp1 progress pictures (Kim lab SSp, 1 mm cube)

Image (left) and vessel graph (right), same view, unless noted. Array axes: s = depth y, r = 1000 - z, c = x.

- 17 Dec 2026, report (a), first graph (16,311 segments, 1,634 openings, 0 interior ends): a1-a8.
  a1 whole box seen along x, a2 seen from the top, a3 pial layer, a4 deep capillaries, a5 12 random dead-end joins
  (red = path joined along the image), a6 surface vessels in the raw image (section banding visible), a7 thin slab
  through a pial vein, a8 mask on deep capillaries.
- 17 Dec 2026, review (b) in progress: b0 pial layer before, b1 after the wide pial vessels got one clean centerline each
  (red = wide vessels). The flat structure with straight section-cut ends above the main vein (lower left, bands) is
  treated as an image artifact and left out. b1 updated after the A/B confluence clean-up (one centreline along vein B).
- 17 Dec 2026, report (b), review, audits and diameters (15,359 segments, 1,458 openings, 0 interior ends):
  b2 crossing audit: 6 examples in 44 um boxes, three thin projections each (cyan = graph after the audit, red = the
  vessel split off and passed by, + = the old junction); the middle column is the sharp plane, the others include the
  blurred z axis. b3 arteriole (red) / venule (blue) labels: pial vessels in the top view, penetrating trunks in the
  side view. b4 small-loop audit: 4 loops found to be one lumen (doubled path removed) and 2 kept as two vessels.
  b5 fitted diameters, one per segment, top view of the pial layer and side view of the whole box.
- 18 Dec 2026, artery-vein audit: b6 every artery-vein case (row 1 pial artery D on vein B: wall seen, split; the
  others: vessels that open into a pial vein, kept as possible shunts; the E-B link was split by hand from the top
  view). b7 the B/D/E area after the fix (red artery, blue vein, orange unlabelled > 6 um): D and E are joined to each
  other above vein B and no longer touch it.
- 18 Dec 2026, bright blobs and '+' junctions: c1 six of the 37 bright compact blobs (gel clumps / debris) that the
  network touched, before (left 3) and after (right 3): vessels running through are kept, vessels that only met inside
  the blob are cut and pruned back. c2 six of the 102 '+' junctions split (43 branch pairs on opposite sides of a
  mother vessel, 59 four-way nodes); magenta is the vessel that now passes over or under the mother.
- 18 Dec 2026, doubled paths: c3 five of the 13 places where a thinner path ran inside a wider vessel's lumen (a second
  track through one vessel), before (left 3) and after (right 3): the thinner path is removed and anything it carried
  is reattached to the wider vessel. One of these made the mesh fail ("not a clean sheet") at s252 r372 c541.
- 18 Dec 2026, small loops: c4 three loops with a hole under 3.5 um and no gap in the image (a link dropped) and two
  with a gap (kept, bowed open to >= 2.25 um), before (left 3) and after (right 3). 105 dropped, 50 kept in all.
- 18 Dec 2026, final mesh: d1 the SSp1 model seen along z (arterial red, venous blue, width ~ diameter) and two 60 um
  close-ups of SSp1_Mesh (--size 0.39, 141.5M triangles): a big-vein junction cluster and the capillary crotch that
  gave slivers at --size 0.38.
- 18 Dec 2026, blur artifacts removed: d1 redrawn. 17 wide short "vessels" along the blurred axis inside a crossing
  vessel (dark beyond it in the image) are gone; at the big-vein cluster (middle) the vein is one path and the
  capillaries it carried meet it at their own 3-way junctions. SSp1_Mesh rebuilt at 0.39: 141.3M triangles, 0 under 20 deg.
