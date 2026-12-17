# Hernandez Fig 1 network, version 2

Box 580 x 377 x 580 um, y shortest. 242 openings, numbered as in v1. v1 is in `latest_geometry`.

- `BG1-2_Mesh`: CFD surface mesh (Abaqus-style INP text, named without an ending), 26.7 million triangles, mean side 0.389 um. Same layout as v1.
- `MyGeom.dat`: the same mesh as the INP, node for node, for Tecplot (2.2 GB).
- `MyGeom_coarse.dat`: the surface at 1.1 um, 3.2 million triangles, for quick plotting.
- `Hernandez_Fig1_v2.mvcad`: project in the new compact format. Needs MVCAD from 13 December 2026 or later (the website, once updated).
- `Hernandez_Fig1_v2_plain.mvcad`: the same project for older MVCAD versions, such as the installed Windows app. Auto Sweep is off; the app's own sweep does not use the new kernel.
- `pressureBC_InputDeck.csv`, `Injection_InputDeck.csv`, `Injection_FreqDeck.csv`: decks for this geometry. All 108 inlets on, independent of any RBC bank; the frequency deck assumes 46 um3 cells and dt 0.001.
- `openings_1d_flow.csv`: pressure, flow and speed at every opening. `Hernandez_Fig1_v2_openings.csv`: positions and diameters.
- `diameters_v1_v2.csv`: v1, image and v2 diameter of every segment.

## How the diameters were set
- One diameter per segment. It changes only at junctions, over a smooth transition.
- Along the flow, arteries never widen at a split and veins never narrow at a merge. In capillaries this is a preference.
- The raw stack is a reference: trusted less where a segment is short or its readings disagree.
- 226 of 1,994 segments (5.3% of the length) differ from v1 by more than 20%.
- Orders A1-A5 and V1-V5 are by diameter: below 8, 12, 17 and 24 um, and above.
- 7 links were removed. Each closed a loop with a hole under 3.5 um, where two walls touched in the image threshold.

## Centerlines (revised 13 December 2026)
- No bend is tighter than 1.3 times the vessel's own radius. Before, 7 places were tighter than the radius and the wall folded, 4 of them on vein 4 (openings 23 and 94).
- Every opening stays on its face and moved by at most 0.35 um in this step. Half of the centerline is within 0.2 um of the axis in the image, 99% within 1.6 um. The largest shift, 9 um, is in the turns to the faces.

## Openings moved apart (14 December 2026)
- Every pressure patch now reaches 2 um past its opening on all sides (less only at the edge of a face), and no two patches overlap. See `pressure_patches_before_after.png`.
- Opening 238 moved 7.5 um in z, away from 23. Its junction 14 um from the face moved 3.5 um. Openings 157 (-3.9 um in x), 220 (+2.7 in z), 107 (+2.4 in y), 77 (+2.4 in y), 84 (-1.4 in y) and 158 (+0.9 in x) moved away from 141, 199, 95, 43, 49 and 141. The shift fades out within 35 to 50 um along each vessel. All other centerlines are unchanged.
- Opening pressures are the same as before. Flow changed by more than 1% in 3 of 1,994 segments (at most 2.6%), and no direction changed.
- The set from before this step is in `v2/work/before_238`. Do not mix its files with these.

## Arteries and venules (arteries_and_venules.png)
- 81 artery segments (4.7 mm), 91 venule segments (4.4 mm), 1,822 capillary segments (93.2 mm). 64 of the artery and 60 of the venule segments carry the paper's own label from Fig. 1e.
- The other 17 and 31 (lighter shades) are our call, from what they connect to and their size. Remake: `v2/post/av_prep.py` on the fine .surf, then `av.py`.

## Comparison images (comparison_images)
- In vivo vessel channel and the model surface, same camera, scale and region. 1: slices 87 to 147. 2: slices 232 to 292, left half in vivo, right half model. 3: the whole block.
- The in vivo side is denoised lightly and its brightness evened out over depth. Nothing is drawn from the model.
- The files ending in _raw use the stored pixel values of the authors' TIFF (Fig. 1a, vessel channel) with no filter, background or brightness correction, on a linear gray scale. 1: brightest pixel of slices 87 to 147, black 46, white 272. 2: slices 232 to 292, black 48, white 288. 3: see-through view of the whole stack (values under 55 clear, over 200 densest), from another side than the first 3D image, with the model drawn see-through as well.
- 99% of the model's centerline length inside the image lies on vessel signal. The same centerlines shifted by about 20 um score 35%.

## Settings in NetworkCode_Cuda for this case (read from the code on 13 December 2026, not run)
- input3d.dat11: Lx 580, Lstar 5.2, dt 0.001, xBC 7, Use RBC 1, Inject RBC 1, mesh name BG1-2_Mesh.
- params.h: NX 1440, NY 937, NZ 1440 gives the box exactly, 0.403 um cells. Any NX that is a multiple of 20 also fits, with NY = 0.65 NX + 1 and NZ = NX. The pressure patches were checked for NX 1080 to 1920.
- params.h: Nrbc is 750 now. The network holds about 15,000 cells at 20% and 25,500 at 35% by volume, at 46 um3 each.
- Memory for the 15 full-grid arrays at NX 1440 with RBCs: 233 GB in double precision, 117 GB in single, before the cells. The code uses one GPU.
- The note in input3d.dat11 says the Stokes solver (Re 0) is validated for xBC 2 and 4. This case needs xBC 7.

## Post-processing files (checked on 14 December 2026 with the code's own readers, not run in the solver)
- `BG1-2_CentMesh`: 1,994 branches, 102,641 line elements of about 1 um, um units. One branch per vessel segment between junctions, numbered A5 to A1 (1-81), capillaries (82-1903), V1 to V5 (1904-1994). Every branch runs along the 1D flow direction.
- `Branch_InputDeck.csv`: sign 0 everywhere, so a positive flow rate or pressure drop agrees with the 1D model. Trims cut each end back to the wall of the vessel it meets, up to 60% of short branches, and are 0 at openings. flowFrac puts the flow face where the code's sampling plane reads the vessel best.
- `post_input3d.dat11`: everything on except the time-averaged Eulerian fields. That file would be 187 GB in double precision at NX 1440, with a second copy while it is updated. Flag 5 turns it on.
- `Branch_Map.csv`: for every branch, the segment, order, diameter, openings, neighbors, and 1D flow, speed and pressures, also in code units. `flow_face_ratio` is what the code's flow face would read for the 1D flow, divided by that flow.
- First run: set "Read or Regenerate CenterlineData.bin" to 1 and post processing to 1 in input3d.dat11. Afterwards 0 is enough, unless the mesh, grid or trims change.
- The code writes its own `MyGeom.dat` in the run folder. Keep the one from here somewhere else.
- Flow rate: the code's face is always parallel to y, so it misses part of steep vessels. 110 of 1,994 branches would read more than 20% off (6 arterioles, 19 venules, 85 capillaries).
- Branch WSS: near trimmed junctions the code gives wall points to a vessel farther away, 18.5% of the wall area here. This affects `wss_branch*.dat`, `WSS_branch` and the cell-free layer, not the WSS at each point. Geom2 shows the same. `wall_branch_limit.patch` leaves those points without a branch and brings it to 0.15%. It was tested outside the solver and is not applied.

## Known limits
- Junction rounding is nominally 3 um radius. It is smaller where vessels run side by side, so that gaps stay open, and 1 um at three capillary junctions around X 379, Y 224, Z 267.
- At 9 tight crotches the mesh was smoothed locally and sits up to 0.4 um off the designed wall.
- Segment 751 is 4.4 um wide here but reads 7.9 um in the image.
- Two small capillary loops are filled in the mesh, so each is a small pocket instead of a ring: segments 1110, 1585 and 1874 (near x 512, y 141, z 263) and segments 84, 85 and 519 (near x 548, y 9, z 237). The wall there is closed and sound. Found on 14 December 2026 by comparing the mesh with the centerline graph.
- Capillary flow directions and opening pressures are estimates. 8 slow capillaries (0.33% of the length) flow against the direction used for their diameter.
- None of the input files has been run in the CUDA code. There is no v2 STEP file.

Remake: `v2/export.py`, `v2/smooth.py 140 100`, `v2/move238.py 7.5 50 1e-4` and `v2/spread.py` (each reads a saved copy of the model named at its top), `v2/make_mvcad.py`, then `node scripts/network.mjs build` in MVCAD, `v2/check.py`, `v2/flow/net.py`, `opt4.py` or `keep_p.py` (keeps the opening pressures), `decks.py`, `v2/post/write.py`.

How to build the next network: `../HOW_TO_BUILD_GEOMETRY.md`.
