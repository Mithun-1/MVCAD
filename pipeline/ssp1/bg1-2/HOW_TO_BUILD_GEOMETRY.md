# How to build a vessel network geometry for CFD

Dec 14, 2026. The same guide with a drawing of the build order: https://claude.ai/artifact/KYDL2icXrVEQkXZEY6jBRd

## Start here

A geometry is finished when the wall mesh, the flow decks and the centerline files all come from the same model and pass every check in [Checks and limits](#checks-and-limits). BG1-2, the Hernandez Fig 1 cortex network, is the worked example: 1,994 vessel segments, 242 openings and 26.7 million triangles in a 580 × 377 × 580 µm box.

Work on a copy. Make a new folder for the new network, copy the scripts you need, and leave `D:\Mithun_Files\Hernandez_Fig1_network` and `D:\Mithun_Files\CudaDevelopment\NetworkCode_Cuda` as they are.

### Rules from Mithun

These apply to every network unless Mithun says otherwise.

1. A vessel keeps one constant diameter between junctions. Diameter changes only at a split or a merge, with a smooth transition.
2. Flow runs A5 to A1, then capillary, then V1 to V5. Arteries split on the way down and veins merge on the way out. A path normally does not split, merge and split again.
3. Question large diameter changes. They can be image artifacts, so a raw-stack reading is a reference and not the truth.
4. Junctions are rounded by the geometry engine, nominally to a 3 µm radius.
5. Every boundary vessel ends flush with a box face. The box may extend about 10 µm past the image to allow this.
6. Every opening has its own pressure patch with clear room around it. A small vessel may be moved, or sent to another face, to get that room.
7. The shortest side of the box is y, and the model is built in that frame from the start.
8. Maximum mesh size is 0.4056 µm, the lab's gmsh setting. 30 million triangles is not too many.
9. Do not test or size anything against the current red cell banks. New mouse cells are coming.
10. Mesh names follow `BG1-2_Mesh` for the wall and `BG1-2_CentMesh` for the centerlines, without a file ending.

### Where things are

Paths below are relative to `D:\Mithun_Files\Hernandez_Fig1_network` unless they start with a drive.

| What | Where |
| --- | --- |
| Delivered files and their notes | `v2_geometry`, with `README.md` |
| Current pipeline: diameters, centerlines, mesh, checks | `v2` |
| 1D flow and decks | `v2\flow` |
| Centerline mesh and post-processing decks | `v2\post` |
| Pictures of image against model | `v2\compare` |
| Image to vessel graph | `cleanup\scripts`, then `cfd_model\scripts` |
| Artery and vein labels, first flow fit | `flow_1d` |
| Geometry engine | `D:\Mithun_Files\MVCAD\scripts\network.mjs` |
| Smallest working example, and the segment graph for a new network | `v2\example` |

Python 3.11 needs numpy, scipy, numba, scikit-image, networkx, tifffile, pandas and matplotlib. The engine needs Node 24 and the Zig compiler already in `D:\Mithun_Files\MVCAD\.tools`.

## Inputs and frame

Settle the pixel size, the axes and the box before anything else. Every later file carries them, and changing them late means redoing the mesh, decks and centerline files together.

### From an image stack

- Find the vessel channel and the slice order. In the Hernandez stack the vessel channel is every second page, starting from the second.
- Get the pixel size from the metadata or the paper, and write down which one. For BG1-2 the field width of 560 µm over 1024 pixels is an assumption. The authors' own figure file implies 555.5 µm, so the model may be 0.8% too large.
- Resample to 1 µm cubes and keep that volume. Its last row and column were zero here, which made false vessels along the edges, so copy the neighbor row and column over them.
- Look at the stack by eye at several depths. Note dim regions, because thresholds fail there first.

### From a drawing or a CAD centerline

Skip the image steps. Put the centerlines, one diameter per segment and the box straight into a project file, as `v2\example\y_network.py` does, and continue at step 8 of the build. Check the bends and the room between openings first.

### The frame

BG1-2 maps image to model like this, in µm:

- x = image column + 10.5
- y = slice + 8
- z = 569.5 − image row

It is a rotation and not a mirror image. Check that for a new mapping: with image axes in the order column, row, slice, the determinant of the axis matrix must be +1. Voxel centers fill x and z from 10.5 to 569.5, and y from 8 to 369. Everything between that and the faces is extrapolated vessel.

### Box and solver grid

Choose box sides that the solver grid can meet exactly with cubic cells:

- NX cells along Lx, NZ = NX × Lz / Lx, and NY − 1 = NX × Ly / Lx. All three must be whole numbers.
- For 580 × 377 × 580 µm that gives NX in multiples of 20. NX 1440, NY 937, NZ 1440 has 0.403 µm cells.

Number the openings once and keep the numbers for good. Decks, pictures and conversations all refer to them.

## Build steps

Each step reads the file the step before it wrote, so run them in order and look at the result of each before going on. Steps 1 to 4 turn the image into a vessel graph, steps 5 to 8 turn the graph into a mesh.

Build order:

1. Segment the image
2. Vessel graph, one path per vessel
3. Review by eye, edits in JSON files
4. Place openings, square to the faces
5. First 1D flow, for directions
6. Diameters, one per segment
7. Centerlines, with the bend limit and gaps
8. Model file `v2_model.npz`
9. Wall mesh with `network.mjs build`
10. Final 1D flow, for opening pressures
11. Decks and branch files
12. All checks. If one fails, go back to the model file
13. Hand over one set with one README

When a check fails, change the model file and rebuild everything after it. Never patch the mesh, a deck or a branch file alone.

### 1. Segment the image

`cleanup\scripts\seg_vessels.py STACK.tif OUT_DIR`, then `cfd_model\scripts\s0_volume.py`.

Smooth by 1 µm, remove the background in each slice with a 41 µm square, even out the brightness over depth, then use a two-level threshold (Otsu and half of it). Close 1 µm gaps, fill cavities, and drop objects under 1,000 µm³. Do not trust the diameters of this mask.

### 2. Make the centerline graph

`cleanup\scripts\network.py` for a first graph, then `s1_evidence.py`, `s2_rebuild.py` and `s3_graph.py` in `cfd_model\scripts`.

This recenters every path on the raw image and drops paths the image does not support: contrast under 2.0 times the noise, or 2.6 in the deepest slices. It then redraws the skeleton so one vessel has one path. `s3_graph.py` merges duplicate junctions, removes dead ends and assigns open ends to faces. The first graph went through a dead-end review before this (`end_evidence.py` and `apply_decisions.py` in `cleanup\scripts`), and s1 and s2 read the result from `cleanup\final2\graph_v1.pkl`.

### 3. Look for missed vessels and review by eye

`s7_missed.py` and `s8_local.py` list bright vessels the graph does not cover. `s9_extend.py` joins them along bright paths.

Then review region by region with `view.py`, which draws the image next to the graph. Corrections go in a JSON file in `edits` or `edits2` and never into the graph by hand, so a rerun keeps them. There are three kinds: `delete` at a point, `trace` along the bright path between points, and `line` straight between points. `cfd_model\REVIEW_BRIEF.md` has the review rules. The main ones are:

- Get every vessel wider than about 8 µm right first.
- Never invent a connection because a vessel fades out.
- Vessels that pass close in different slices are not joined. Check the side view.
- A dead end carries no flow, so it must connect, leave through a face, or go.

### 4. Place the openings and a first centerline

`s4_geometry.py NET.pkl GEOM.pkl`, then `s4b_exits.py GEOM.pkl GEOM2.pkl`, then `s6_check.py GEOM2.pkl`.

This gives a first radius, smooths the paths, keeps walls apart and turns open ends square to their face. It takes about 3 to 6 minutes.

### 5. Choose one diameter per segment

`v2\measure.py`, then `v2\diam.py`.

`measure.py` straightens every segment and reads its width at half brightness from rays that run sideways, because the microscope blurs along depth. `diam.py` then fits all segments at once. It weighs each reading by how long and how steady it is, forbids arteries from widening at a split and veins from narrowing at a merge, and prefers parent³ ≈ sum of children³. The smallest diameter allowed is 3.2 µm for capillaries and 4 µm for arteries and veins.

`diam.py` needs flow directions, so it needs a first 1D flow. Run that once on the first diameters, choose the final diameters, then repeat the flow at the end.

### 6. Final centerlines

`v2\geom.py`, `v2\export.py`, then `v2\smooth.py 140 100`.

`geom.py` decides which vessels run straight through each junction. `export.py` moves everything to the model frame and writes the model file. `smooth.py` smooths all vessels together with four aims: stay on the image axis, keep walls at least 1.3 µm apart, meet faces squarely, and never bend tighter than the vessel allows.

Then run `v2\bends.py` and `v2\loops2.py`. Fix every bend tighter than the vessel radius. Decide on every loop with a hole under 3.5 µm: either drop the link, if the image shows two walls touching, or keep it and lower the rounding there.

### 7. Give the openings room

`v2\spread.py` moves the smaller vessel of each pair whose patches would meet, and fades the shift out along that vessel. It reads the rims from a built mesh, so build once, spread, and build again. `v2\move238.py` did one larger move by hand and shows how to shift a junction as well.

### 8. Build the mesh

```bash
python make_mvcad.py final3/NAME.mvcad
node D:/Mithun_Files/MVCAD/scripts/network.mjs info final3/NAME.mvcad
node D:/Mithun_Files/MVCAD/scripts/network.mjs build final3/NAME.mvcad final3/NAME --size 0.38 --surf --inp --dat --spots
```

The whole BG1-2 mesh takes about 90 seconds. A size of 0.38 gives a mean side of 0.389 µm. Use `--size 1.1 --dat` for a light copy to plot, and `convert IN OUT --json` for a project that older MVCAD versions can open.

Rules the engine follows:

- A curve is a vessel, and a point shared by two curves is a junction.
- The diameter on a node belongs to the span that ends at that node. The first node has none.
- An end is open only if it lies exactly on a box face, within 0.000001 µm.
- A point named `Opening 12` becomes opening 12. Others are numbered in curve order.
- Rounding is given as a diameter at the junction, so 6 means a 3 µm radius.
- The result is a mesh. There is no STEP file for a whole network, and the app's Auto Sweep does not use this engine.

`v2\rebuild.sh` runs step 8 and everything after it for BG1-2, in about the order a new network needs.

## Flow, decks and centerline files

The 1D flow sets the opening pressures, the inlet list, the injection timing and the direction of every branch. Run this part again after any change to the mesh or the centerlines, because all of these files carry positions from them.

### 1D flow

Run in `v2\flow`: `net.py`, then `opt4.py` or `keep_p.py`, then `decks.py`.

- `net.py` turns the model into segments and nodes.
- `solve.py` holds the equations: Poiseuille flow in each segment, the Pries 1992 viscosity at 35% hematocrit, and mass conserved at every junction.
- `opt4.py` fits the opening pressures so arteries flow away from their inlets, veins flow to their outlets, and speeds come near measured values for each vessel size. Its bounds are 10 and 45 mmHg.
- `keep_p.py DECK.csv` keeps the pressures of an existing deck and only recomputes the flow. Use it after a small geometry change. A refit can land on another solution that fits equally well, and it moved pressures by up to 2.4 mmHg here.

Arteries and veins need labels first. For BG1-2 they come from the authors' Fig 1e, matched to the model by `flow_1d\reg.py` and `label.py`. Without such a figure, use vessel size and what each vessel connects to, and mark those labels as your own call. 48 of the 172 labels in BG1-2 are of that kind.

### Decks

`decks.py` writes these into `v2\flow\decks`, in solver units:

| File | One row per | Notes |
| --- | --- | --- |
| `pressureBC_InputDeck.csv` | opening | A rectangle that reaches 2 µm past the rim, and one pressure |
| `Injection_InputDeck.csv` | inlet | Center sits 1.5 µm inside the box |
| `Injection_FreqDeck.csv` | inlet | Steps between cells, for 46 µm³ cells and dt 0.001 |
| `openings_1d_flow.csv` | opening | Pressure, flow and speed in plain units |

Units: length 5.2 µm, speed 5 mm/s, plasma 1 cP, so one pressure unit is 0.9615 Pa. Solver faces are Xmin 1, Ymin 2, Xmax 3, Ymax 4, Zmin 5, Zmax 6. The engine's `.surf` file numbers them Xmin, Xmax, Ymin, Ymax, Zmin, Zmax from 1 to 6, so convert.

### Centerline files

Run `write.py` in `v2\post`. It writes straight into the hand-over folder.

- `BG1-2_CentMesh`: one branch per segment between junctions, in line elements of about 1 µm, in µm. Each branch is one `*ELEMENT, type=T3D2, ELSET=BranchN` section. Node and element numbers run without gaps, and there are no `*ELSET` sections.
- Branches are ordered A5 to A1, capillaries, V1 to V5, and each runs along the 1D flow. Orders change at 8, 12, 17 and 24 µm.
- `Branch_InputDeck.csv`: `trimStart` and `trimEnd` are shares of the branch cut off at each end, back to the wall of the vessel it meets. They are 0 at openings and together at most 60%. `flowFrac` is where the flow face sits.
- `post_input3d.dat11`: the switches. Time-averaged Eulerian fields are off, because that file would be 187 GB at NX 1440.
- `Branch_Map.csv`: what each branch is, with its 1D flow and pressure. Read results next to this table.

### Pictures and hand-over

`v2\post\av_prep.py` and `av.py` color arteries red and venules blue. The scripts in `v2\compare` put the image and the model side by side. Keep image and model panels on the same camera, scale and region, and draw nothing from the model into the image panel.

The hand-over folder holds one set only. Move an older set elsewhere before writing a new one, as `v2\work\before_238` does, so files of two versions never mix. Give it a `README.md` that says what each file is, what was checked and what was not.

## Checks and limits

A mesh that builds without errors can still be wrong, so run every check on the files you hand over. Report the numbers, and say plainly what was not checked.

| Check | Script in `v2` | Limit | BG1-2 |
| --- | --- | --- | --- |
| Closed surface, all triangles facing one way | `check.py PREFIX` | Every inner side used twice, 0 wrong | 0 wrong |
| Open sides only at openings | `check.py` | Same nodes as the opening sets | Same |
| Walls crossing each other | `check.py` | 0 pairs | 0 of 121 million tested |
| Triangle side | `check.py` | Mean under 0.4056 µm | 0.389 µm |
| Triangle angles | engine output | Worst above 20° | 24.9° to 107.9° |
| Tecplot file equals the mesh | `check_dat.py DAT SURF` | Same nodes and triangles | Same |
| Bend radius over vessel radius | `bends.py` | Above 1.3 everywhere | 1.33 tightest |
| Small loops still open | Euler number, `loops2.py`, `hole.py` | Equal to the graph | 2 loops filled, see below |
| Triangle direction as in Geom2 | `orient.py MESH` | Same as Geom2 | 0.995 in both |
| Room around each opening | `margins.py` | 2 µm, no overlaps | 2.0 µm, 0 overlaps |
| One pressure per opening on the grid | `flow\decks.py` | 0 wrong cells on 3 grids | 0 wrong |
| Decks match the mesh | `deck_vs_inp.py` | 0 bad rows | 0 bad rows |
| Flow in equals flow out | `deck_vs_inp.py` | Equal | 13.127 nL/s both |
| Centerline inside the wall | `post\fit.py` | 0 points outside | 0 of 102,641 |
| Files load in the solver's readers | `post\codetest` | All accepted | All 3 accepted |
| Centerline on image signal | `compare\support.py`, `ctl.py` | Far above a shifted copy | 99.1% against 35% |

### The Euler number

This one number shows whether a loop closed or a wall tore. For a graph with V nodes (openings included), E segments and b openings, the mesh should have:

```latex
\chi = 2(V - E) - b
```

The engine prints the mesh's own value at the end of a build. Each unit of 2 above the expected value is one loop whose hole filled in. Each unit of 2 below is an extra hole or bridge between walls.

BG1-2 has V 1,464, E 1,994 and b 242, so the graph gives −1,302. The mesh has −1,298, so two loops are filled. Both are triangles of short vessels, 28 and 29 µm around, whose walls overlap across the middle:

- segments 1110, 1585 and 1874, near x 512, y 141, z 263
- segments 84, 85 and 519, near x 548, y 9, z 237

The wall is sound there, but each place is one small pocket and not a ring. Always compare with the graph. Comparing only with the previous mesh hid this in v2.

### Look at it

Numbers miss what an eye sees in seconds. Before hand-over, render the widest vessels, all crotches of the large veins and arteries, every opening pair closer than 5 µm, and any place the engine lists with `--spots`. Mithun found the fold on vein 4 by looking.

## Mistakes made on BG1-2

Most of the rework came from checking too little of the model, or from checking against the last version when the target was something else.

| What went wrong | Why | Do this |
| --- | --- | --- |
| A vein folded into itself near its opening, at 7 places in all | The bend radius was smaller than the vessel radius | Run `bends.py` before every mesh. Keep the ratio above 1.3 |
| A smoothed hairpin shrank and its legs swapped | Points were matched to the nearest place on the image axis | Match each point to its own place along the vessel, and hold the junctions |
| Large vessels looked jagged, like a ladder | Diameter followed every local reading | One diameter per segment, with a smooth change at the junction |
| A 3 µm rounding filled a small capillary loop | The rounding ball was wider than the hole | Use a 2 µm rounding diameter at those junctions |
| 7 loops too small for the image | Two walls touched in the threshold | Drop the link when the hole is under 3.5 µm and the image shows no gap |
| Two filled loops were missed until this guide was written | The Euler number was compared with the last mesh | Compare it with the graph |
| One crowded pair of openings was reported when there were seven | Only the pair that looked worst was checked | Measure every pair with `margins.py` |
| Opening pressures jumped by 2.4 mmHg after moving one small vessel | The flow fit has several good solutions | Use `keep_p.py` for small changes |
| `Branch_Map.csv` listed openings one too low | Opening numbers inside `net_lab.pkl` start at 0 | Add 1 in every file you hand over, and check one opening by position |
| One short capillary got no wall points at all | Its trims left almost nothing | Cap the trims. Branch 978 has 0.1 at both ends |
| An old coarse `.surf` still had the fold | It was never rebuilt | Read only the fine `.surf` in `v2\final` |

Scripts stumble on small things too:

- Write text files with `encoding='utf-8'`, or Windows picks another one.
- Give subprocess calls the full path of the program.
- In Git Bash, paths such as `/d/...` work in the shell and not inside Python or Node.

## Using the scripts on another network

The scripts were written for BG1-2 and have its paths, numbers and box written into them. Search your copy for each item below before the first run.

| Tied to BG1-2 | Where |
| --- | --- |
| Folder paths | top of `export.py`, `make_mvcad.py`, `rebuild.sh`, the `O=` and `W=` lines in `cfd_model\scripts` and `cleanup\scripts`, and `orient.py, wall.py, trims.py and fix.py` |
| Box 580 × 377 × 580 and the 10.5, 8 and 569.5 offsets | `geom.py`, `export.py`, `check.py`, `margins.py`, `spread.py`, `flow\net.py`, `flow\decks.py`, `post\build.py`, `compare` |
| Image size 362 × 560 × 560 | `SHAPE` in `s3_graph.py` and `netio.py` |
| The count of 242 openings | `geom.py`, `margins.py`, `spread.py`, `patch_fig.py`, `flow\decks.py` |
| Dropped links (`DROP`) | `export.py` |
| Small roundings (`SMALL`, junctions 1332, 1333, 1440) | `make_mvcad.py` |
| Openings known as arteries or veins, in or out (`IN`, `OUT`) | `flow\solve.py`, `flow\opt4.py` |
| Trims of branch 978 | `post\build.py` |
| Single-place fixes by coordinate | `s4_geometry.py` (radius override), `s4b_exits.py` |
| Opening 238 | `move238.py`. Do not run it on another network |
| Comparisons with v1 | `export.py` (opening numbers), `flow\opt4.py`, `flow\decks.py` last line, `table.py` |

### Gaps you will meet

- A new network has no earlier mesh, so make its segment graph with `python v2\example\graph_from_geom.py GEOM2.pkl net_lab.pkl`. On the BG1-2 geometry it gives the same 2,001 segments, nodes and points as the graph used for v2. Its diameters are first guesses, and short segments beside a wide vessel come out too wide.
- `net_lab.pkl` is a dictionary. `S` is a list of segments with `a` and `b` (node numbers), `P` (points as image column, row and slice + 10 µm), `s` (length along the points), `r` (radius), `L`, `D`, `Dh` (diameter) and `lab` (`A`, `V` or empty). `X` holds node positions, `at` lists the segments at each node, `open` maps a node to its opening number from 0, and `cls` has `A`, `V` or `-` per segment.
- For the first flow, set `IN` and `OUT` in a copy of `solve.py` and call `run()`. It returns the opening pressures p. Then save `Q = QM@p`, `P = T@p/MMHG` and `cls` as `new.pkl`, which is what `diam.py` reads.
- `diam.py` also loads `fits4.pkl` and never uses it. Remove that line.
- `opt4.py` starts from the v1 pressures and compares with them. Give it the pressures of the first flow in that place.
- `raw_fixed.npy`, `edt.npy`, `norm.npy`, `z.npy` and `edt2.npy` in `cfd_model\work` were deleted to save space. `s0_volume.py`, `s8_local.py` and `s9_extend.py` make them again.

### The model file

`v2\work\v2_model.npz` is the single source for mesh, flow and centerlines. To change a vessel, change this file and rebuild.

| Key | Content |
| --- | --- |
| `P`, `off` | Centerline points in µm. Curve c is `P[off[c]:off[c+1]]` |
| `runs` | One row per segment: curve, first point, last point, segment |
| `D` | Diameter of each segment |
| `J` | One row per curve at a junction: junction, curve, point, kind |
| `open`, `open_xyz` | Curve and end of each opening, and its position |
| `box`, `cls`, `Dm` | Box, artery or vein or capillary, image reading |

Segments and openings count from 0 inside Python and from 1 in every delivered file.

## Solver facts

These were read from NetworkCode_Cuda on 13 and 14 December 2026. The BG1-2 files have not been run in the solver.

- In `input3d.dat11`: Lx 580, Lstar 5.2, dt 0.001, xBC 7, RBC use and injection on, mesh name `BG1-2_Mesh`. Set CenterlineData.bin to 1 on the first run, and again whenever mesh, grid or trims change.
- In `params.h`: NX, NY and NZ for the grid. `Nrbc` is 750, and BG1-2 needs about 25,500 at 35% hematocrit.
- A note in the code says the Stokes solver is validated for xBC 2 and 4. This kind of network needs xBC 7.
- The code writes its own `MyGeom.dat` in the run folder, so keep yours elsewhere.
- The flow-rate face is always parallel to y. Steep vessels read low: 110 of 1,994 branches are more than 20% off. Compare with `flow_face_ratio` in `Branch_Map.csv`.
- Near trimmed junctions the code gives wall points to a vessel farther away, 18.5% of the wall area here. This affects branch averages of wall shear stress. `wall_branch_limit.patch` brings it to 0.15%. It was tested outside the solver and is not applied.

## Still open on BG1-2

- Two small capillary loops are filled in the mesh, as described under [The Euler number](#the-euler-number).
- Opening pressures and capillary flow directions are estimates.
- 48 artery and vein labels are our own call.
- Segment 751 is 4.4 µm in the model and reads 7.9 µm in the image.
- The pixel size is assumed, and may be 0.8% too large.
