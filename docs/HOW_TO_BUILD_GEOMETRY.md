# How to build a vessel network geometry for CFD

The lab's build guide, rewritten for the MVCAD agent kit (Dec 20, 2026). It keeps the rules, checks and limits of
the Dec 17, 2026 guide (BG1-2, with the crossing check, the + junction and blob rule and the reference geometries)
and points every step at a `pipeline/` step of this kit. Read [AGENTS.md](../AGENTS.md) first for the case folder,
the viewer and the commands; this guide is about getting the geometry right.

## Start here

A geometry is finished when the wall mesh and the centerlines come from the same model, the human reviewer has no
open flags, and every check in [Checks and limits](#checks-and-limits) passes. Compare yours with the
[worked examples](#worked-examples) and the [lab's reference geometries](#reference-geometries-what-cfd-ready-looks-like).

Work in a case folder (`cases/<name>/`). Never write into the folder that holds the images, and never edit a lab
geometry folder in place: copy a file out.

### Rules from Mithun

These apply to every network unless Mithun says otherwise.

1. A vessel keeps one constant diameter between junctions. Diameter changes only at a split or a merge, with a smooth transition.
2. Flow runs A5 to A1, then capillary, then V1 to V5: arterial inflow, splits at bifurcations down to the capillaries, then merge after merge into the venules. A path that splits, merges and splits again is a hint to check the image there, not a proof of a false connection: 6 to 11% of the capillaries in published networks do it. Two vessels that crossed over each other may have been joined by mistake, so compare such places with the image (see [Crossings](#crossings-vessels-that-pass-over-each-other)).
3. Question large diameter changes. They can be image artifacts, so a raw-stack reading is a reference and not the truth.
4. Junctions are rounded by the geometry engine, nominally to a 3 µm radius.
5. Every boundary vessel ends flush with a box face. The box may extend about 10 µm past the image to allow this.
6. Every opening has its own pressure patch with clear room around it. A small vessel may be moved, or sent to another face, to get that room.
7. The shortest side of the box is y, and the model is built in that frame from the start.
8. Maximum mesh size is 0.4056 µm, the lab's gmsh setting. 30 million triangles is not too many.
9. Do not test or size anything against the current red cell banks. New mouse cells are coming.
10. Mesh names follow `BG1-2_Mesh` for the wall and `BG1-2_CentMesh` for the centerlines, without a file ending.
11. Two branches that leave a vessel at almost the same point (a + junction), and a large non-round blob where several vessels meet, are almost always vessels passing over or under each other, usually an image artifact. Do not connect them there. If one of the two branches is a short vessel that only runs to a face, leave it out.
12. Two vessels stay at least 3 µm apart, measured wall to wall, everywhere except where they join at a junction.

### The pipeline at a glance

Each step is a Python module with its own `--help`, reads what the step before it wrote in `<case>/work/`, and
writes one viewer stage, so the human can follow the build in the browser. Run them from the kit folder:

```bash
python pipeline/run.py cases/MyNet --list                              # steps and their status
python pipeline/run.py cases/MyNet --stack "PATH/TO/TIFFS" --audit-rounds 3 --coarse 1.1   # everything
python pipeline/run.py cases/MyNet --from 03 --to 12                   # after new edits
python -m pipeline.steps.s07_audit cases/MyNet --accept                # one step, with its options
```

| Step | Guide step | What it does | Writes (`work/` unless noted) | Stage |
| --- | --- | --- | --- | --- |
| `01_volume` | 1 | Stack to 1 µm volume, mask, wall distance; mask surface and slices for the left panel | `image.npy`, `soft.npy`, `mask.npy`, `edt.npy`, `volume.json`; `reference/` | mesh |
| `02_skeleton` | 2 | Mask to voxel skeleton on a 0.5 µm raster | `skel_raw.npz` | raw centerlines |
| `03_graph` | 2-3 | Clean graph, review edits applied, dead ends removed, ends given faces | `net.npz` | graph (removed dead ends flagged) |
| `04_geometry` | 4 | Openings square to the faces, first radius, segment graph | `geom.npz`, `seg.npz` | per-point diameters |
| `05_labels` | 5 | Arteriole and venule calls from `edits/labels.json` | `trees.json`, `seg.npz` | labels |
| `06_flow` | 5 | First 1D flow, for directions only | `flow.npz` | flow direction |
| `07_audit` | 3 | Crossings, + junctions, blobs, missed vessels; proposed edits; one view per place | `audit.json`, `edits/audit_proposed.json`, `views/audit_*` | flagged segments |
| `08_diameters` | 5 | Measured and fitted, one per segment | `meas.npz`, `diam.npz` | fit vs image |
| `09_centerlines` | 6 | Through-vessels and smoothing in the model frame | `model.npz` | final centerlines |
| `10_checks` | 6 | Bends, small loops, room between vessels and between openings, Euler number | `checks.json`, `views/check_*` | flagged segments |
| `11_spread` | 7 | Openings moved apart where their patches would meet | `model_spread.npz` | moved vessels |
| `12_model` | 8 | `model/<name>.mvcad`; `--coarse 1.1` adds a light engine mesh | `model/`, `coarse/` | `13_body` (mesh) |

Then `node mvcad.mjs build cases/MyNet --background` makes the full-fidelity mesh in `model/full/` (guide step 9).

Python 3.10 or newer with the packages in `requirements.txt`. numba is optional; without it the wall-contact
searches in steps 04 and 09 are much slower. The engine needs only Node 22 (prebuilt kernels in `engine/bin/`).

## Inputs and frame

`node mvcad.mjs status cases/MyNet` says at any time which step comes next.

Settle the pixel size, the axes and the box before anything else. Every later file carries them, and changing them
late means redoing everything after step 01.

### Set up the TIFF reference

The reference is what the human compares the model with, and what every later step reads. Do it in this order:

1. **Look at the files.** `python tools/stack_setup.py PATH` (usually `SourceFiles/<folder>`; a folder of single-slice TIFFs, one multi-page TIFF or a
   `.npy`) prints the slices, the channels, the grey levels, whether it looks like a mask or raw brightness, and the
   pixel size and spacing when the file carries them in µm. It never writes to the image folder.
2. **Settle what is missing.** Channel (`--channel 2`, or `--pages 1::2` when channels take turns page by page), pixel
   size and slice spacing. Ask the human, or find the paper. If a value has to be assumed, write that in the frame
   `note` and in the report.
3. **Write the frame and a first box.**

   ```bash
   python tools/stack_setup.py PATH --case cases/MyNet --pixel 1 --spacing 1.5 --channel 2
   ```

   This sets `frame.image_to_model` (x = column, y = slice, z = up the image) and, when the case has no domain yet, a box
   about 10 µm past the image. It prints the numbers to type in the Domain panel for that box. If the slices are not the
   shortest side, write the matrix by hand ([The frame](#the-frame)).
4. **Run step 01**, with the command the tool printed:
   `python pipeline/run.py cases/MyNet --step 01 --stack PATH --mode mask --channel 2`. It writes `reference/stack/` (one
   PNG per slice, the raw image) and `reference/mask_surface.stl`, and lists both in `reference/references.json`.
5. **Check it in the viewer**, before step 02. In *In-Vivo*, turn on the TIFF slice and the 3D raw STL mesh together
   and move the slice slider. The vessels in the slice, in its *Binary* version and in the surface must sit on top of each
   other, the slices must run in the right order (a vessel moves smoothly from one to the next), and vessels must
   be about as deep as they are wide; if all of them are flattened or stretched along y, the slice spacing is wrong.
   `work/log.txt` gives the room between the image and each face, and warns when the image sticks out of the box.

When the human changes the box in the Domain panel, the image stays where the frame puts it. Check the room again
and rerun from step 01; if the box became too small, change the frame offsets or ask for a larger one.

### From an image stack: what to watch for

- Find the vessel channel and the slice order. In the Hernandez stack the vessel channel is every second page,
  starting from the second (`--pages 1::2`). A folder of single-slice TIFFs is read in the order of the number in
  the file name; `--glob` picks the files.
- Get the pixel size from the metadata or the paper, and write down which one. For BG1-2 the field width of 560 µm
  over 1024 pixels is an assumption; the authors' own figure file implies 555.5 µm, so the model may be 0.8% too
  large. When the slice spacing is not recorded, infer it from vessel shape (InVivo1: vessels in the image plane
  read 1.5 times wider than thick with 1 µm slices, so 1.5 µm makes them round) and say so.
- Is it a mask or raw intensity? `--mode mask` for segmented masks (vessel at half of full scale),
  `--mode raw` for intensity.
- Step 01 resamples to 1 µm cubes. A last row and column that are zero make false vessels along the edges
  (BG1-2): use `--fix-edges`.
- Look at the stack by eye at several depths (the viewer's slice slider). Note dim regions, because thresholds fail
  there first.

### From a drawing or a CAD centerline

Skip the image steps. Write the centerlines, one diameter per segment and the box straight into a `.mvcad`
(`tools/mvcad_file.py` writes one from numpy columns), set `model` in `case.json` and go to the build. Check the
bends and the room between openings first (the rules of steps 10 and 11 apply).

### The frame

`case.json` `frame.image_to_model` is a 3 × 4 matrix applied to `[column, row, slice, 1]`, giving model µm.
BG1-2 maps x = column + 10.5, y = slice + 8, z = 569.5 − row; InVivo1 maps x = column + 10.5,
y = slice × 1.5 + 9, z = 509.5 − row:

```json
"image_to_model": [[1, 0, 0, 10.5], [0, 0, 1.5, 9], [0, -1, 0, 509.5]]
```

It must be a rotation and not a mirror image: the determinant of the left 3 × 3 must be positive (the pipeline
refuses a mirror). Each image axis maps to one model axis. Put the slice axis on y (rule 7) when the stack is the
thinnest direction. Voxel centres then fill part of the box, and everything between them and the faces is
extrapolated vessel.

Inside the pipeline, arrays are (depth, row, column) on 1 µm cubes (the "volume frame"); all tuned thresholds are in
µm there. Everything written for the viewer or the human is in the model frame.

### Box and solver grid

`case.json` `domain` is the box, `min` at `[0, 0, 0]`. The human sets it in the viewer's Domain
panel, as Lx, L*, Nx, Ny and Nz (Ly and Lz follow); propose one and say so until they do. Choose sides that the solver grid can meet exactly with cubic
cells:

- NX cells along Lx, NZ = NX × Lz / Lx, and NY − 1 = NX × Ly / Lx. All three must be whole numbers.
- For 580 × 377 × 580 µm that gives NX in multiples of 20. NX 1440, NY 937, NZ 1440 has 0.403 µm cells.
- InVivo1, 420 × 70 × 520 µm: NX 1050, NY 176, NZ 1300 gives 0.400 µm cells.

Number the openings once and keep the numbers for good. Decks, pictures and conversations all refer to them. Step 12
numbers them face by face from 1.

## Build steps

Each step reads what the step before it wrote, so run them in order and look at each stage in the viewer before
going on. Steps 01 to 07 turn the image into a vessel graph; 08 to 12 turn the graph into a model.

When a check fails, change the input of the step that caused it (an edit file, a label, a parameter) and rerun from
there. Never patch a mesh, a stage file or a work file by hand.

### 1. Segment the image (`01_volume`)

Raw mode: smooth by 1 µm, remove the background in each slice with a 41 µm square, even out the brightness over
depth, then threshold at two levels (Otsu and half of it). Close 1 µm gaps, fill cavities, and drop objects under
1,000 µm³. Do not trust the diameters of this mask; step 08 measures them on the image. Mask mode: the vessel is
at half of full scale; holes are filled and pieces under 200 µm³ dropped (a thin slab cuts real capillary stubs).

`--axial-peak S` (raw mode, off by default) also drops mask voxels below the share S of the brightest value along
depth within `--axial-window` µm (default 6). It trims the blur that stretches vessels along depth. It was added for
retina no. 2: look at the slices before you use it on another stack.

Step 01 also writes the left panel: a marching-cubes surface of the mask, coarsened to a triangle budget
(`--max-triangles`), and the slices as PNG for the slider.

### 2. Make the centerline graph (`02_skeleton`, `03_graph`)

The mask is upsampled twice, smoothed by 1.0 µm (`--smooth`, sigma; 0.7 µm left hundreds of branches at wall
bumps on retina no. 2) and thinned, so one lumen gives one path. Thinning can delete a whole branch
of constant cross-section; step 02 checks that every thick part of the mask lies near the skeleton and retries
when it does not (stat `lost_mask_parts`).

In a raw stack, step 03 first traces every vessel over about 7 µm across again, as one line in the middle of its lumen:
the thinned mask leaves a ladder of parallel lines in wide or flat veins, and each would become a tube of its own
(`pipeline/wide.py`). Step 04 takes one link out of every small loop without a hole (`pipeline/loops.py`).

Step 03 then joins loose ends across short gaps (a dim stretch, or a break from the thinning) when the
image shows vessel all the way: up to 20 µm ahead (35 µm for long vessels), signal at least 5 times the tissue noise on the whole path, and a
vessel crest, not just the glow of a big vessel. Without it one small gap takes out the whole capillary behind it.
Skip it with `--no-bridge`; the paths are in `work/joins.npz`.

Step 03 merges duplicate junctions, removes dead ends, assigns open ends to faces and drops pieces with fewer than
two openings or under 60 µm. A dead end carries no flow, so it must connect, leave through a face, or go: the
stage shows every removed dead end flagged, so the reviewer can say which ones were real vessels that need a
`trace`. The ones that look like vessels (median radius at least 1 µm, and at least 8 µm and two diameters long) are
not left to chance: step 03 lists them in `work/pruned_dead_ends.json`, counts them in the stage
(`dead_ends_to_review`) and writes a view for each of the first 12 (`views/prune_NN`). The likely real vessels come
first: long, and bright against their surroundings (`on` is the brightness along the middle of the piece, `around`
the brightness 2 to 5 µm outside its wall, other vessels left out; `score` = length × (on − around)). Look at each
one on the slices, from the top. A real vessel whose link to the network was lost gets a `trace`; a sprout of the
mask (haze at the edge of a wide vessel, a whisker at a junction) needs nothing. An entry that names `edits` lies
within 5 µm of an edit's point: often a doubled lumen or a leftover that the edit removed on purpose, so check that
edit first. On retina no. 2, 3 of 77 were real, and all 3 were in the top 7 by score; brightness alone (on / around)
put spurs of 12 to 15 µm first.

A short branch from a junction to a box face (under 4 parent radii + 10 image steps) becomes an opening only when it
is longer than a bump in the parent's wall, its mask reaches the face, and it is the only branch on that vessel end:
thinning grows such branches from wall bumps and from wide vessels cut by a face. The log line "short branches to a
face that are no opening" counts what was dropped. The rule halves the false ones on the test blocks and drops a few
real vessel ends, so the slice review is still needed. `netgraph.STEEP = 0.25` also drops short branches that lie
along the first or last slice; it is off because it cost real ends on the brain blocks.

BG1-2 (raw stack) also recentred every path on the raw image and dropped paths with contrast under 2.0 times the
noise (2.6 in the deepest slices). That evidence step is not in the kit (see [Not in the kit](#not-in-the-kit));
on a raw stack, review the faint vessels by eye instead.

### 3. Review: missed vessels, crossings and edits (`07_audit`, the viewer)

Corrections go in JSON files in `<case>/edits/` and never into the graph by hand, so a rerun keeps them. Files named
`NN_something.json` are applied by step 03 in name order. New files are in the model frame:

```json
{"frame": "model", "edits": [
  {"op": "cut", "ends": [[232.6, 28.1, 197.5], [236.0, 22.0, 199.1]], "why": "H bridge over the arteriole"},
  {"op": "trace", "pts": [[100, 30, 200], [120, 31, 210]], "why": "faint capillary the mask lost"}]}
```

A bare list is read in the volume frame (the format of the BG1-2 and InVivo1 edits). There are seven kinds:
`delete` at a point, `cut` the vessel between two junctions, `cutbranch` to drop the vessel that leaves a junction
toward a point, `uncross` to part two vessels that meet at one junction, `dissolve` to turn a + junction or blob into
vessels that pass through, `trace` along the bright path between points, and `line` straight between points. The
full syntax is at the top of `pipeline/edits.py`. An edit that finds nothing to act on is logged and listed in the
stage stats (`failed_edits`), not applied.

A `delete` takes the vessel nearest its point. When a second vessel is less than 1 µm farther away (two centerlines
drawn in one lumen, or two vessels that pass close), the delete is refused and logged ("delete: refused at"), because
it could take the wrong one after a rebuild. Move the point onto the vessel that should go, or add `"force": true`
once you have checked which one it takes. A refused edit leaves the vessel in, so it is hard to miss: step 03 lists
every edit that did not apply in `work/edits_report.json`, `status` names the refused ones, and `verify` fails until
none is left. Edits that find nothing (old edit files written for an earlier graph) show as a LOOK.

Review rules:

- Get every vessel wider than about 8 µm right first.
- Never invent a connection because a vessel fades out.
- Vessels that pass close in different slices are not joined. Check the side view (a clip slab along y).
- A dead end carries no flow, so it must connect, leave through a face, or go.

The audit also lists mask pieces the graph does not cover ("missed"). Look at each one: a speck or a stub can go; a
real vessel needs a `trace`.

#### Crossings: vessels that pass over each other

Where one vessel passes over another, the two often touch in the mask and the skeleton joins them. This is worst
when the stack is thin or coarse along depth: on InVivo1 (1.5 µm slices, 53 µm deep) an arteriole trunk at 25 µm
depth was joined to a capillary at 16 to 19 µm. The mask often stays saturated all the way between the two, so the
image cannot settle it. The shape of the junction can. Run the audit on the graph before the final geometry, and
again after each round of edits until it finds nothing: `python pipeline/run.py CASE --from 03 --to 07
--audit-rounds 3` accepts the audit's edits round by round (`edits/NN_audit_rK.json`). Without `--accept`, the
proposals go to `edits/audit_proposed.json` (not applied) and one view per place, for the human or the agent to
judge first.

Step 07 finds these shapes, each of two straight vessels at different depths:

- **H bridge.** A short link (under 16 µm) that runs mostly along depth, between two junctions where the other two
  vessels both continue straight on. Cut the link.
- **X junction.** One junction of 4 or 5 vessels, where two of them form a straight line that sits 3 µm or more
  deeper or shallower than the rest, measured 5 to 12 µm out along each vessel. When the other two also form a
  straight line, 1 µm is enough if the mask there is as thick along depth as the two vessels stacked. Part that line
  from the junction (`uncross`), and keep each vessel whole.
- **Stretched X.** Two 3-way junctions joined by a short link, where each vessel on one side runs straight on into
  one on the other side, and the two lines are 3.5 µm or more apart in depth. Join the two junctions and part the
  lines.
- **Rule 11 shapes.** Junctions joined by links under 10 µm (14 µm when both lines run straight through) are grouped:
  - **+ junction.** Two junctions on one vessel, or one 4-way junction, where that vessel runs straight on and the
    other two vessels leave on opposite sides, or together form a second line. A vessel passes over or under.
  - **Branches at one point.** The same, with both branches on one side. Also a crossing. If the smaller branch only
    runs to a face (under about 80 µm), drop it (`cutbranch`). Otherwise treat it like a + junction.
  - **Blob.** Three or more junctions within about 10 µm, or a junction where the mask is much wider than the widest
    vessel (largest inner radius 1.4 times the vessel radius or more). Several vessels pass through one place.
  - Fix with `dissolve`: take out the short links inside, then pair the vessel ends into through-lines. Pair by
    direction first, then by depth, then by size (a vessel keeps its diameter), and never pair two ends that lead to
    the same junction, because that makes a closed loop. With an odd count, one end stays as a real branch on the
    nearest line. Clusters of more than 10 arms are refused: look at those by eye.
- A straight line is two vessels whose directions, measured 3 to 10 µm out, are within about 45° of opposite.
- Small branches of a vessel over 12 µm wide start at its wall, not at its axis. The audit leaves branches that share a
  place on the axis of such a vessel alone, and lists the places where two of them line up past its side (look by eye).
- Depth is the least certain direction. A + junction or a blob is treated as a crossing even when both vessels seem
  to sit at the same depth (rule 11).
- Parting a vessel must not leave a dead end. Compare the dead ends of step 03 before and after.
- **Depth link without signal.** A short link between two junctions that runs mostly along depth (under 2 D + 6
  image steps) needs a vessel ridge in the raw image along its own stretch, past both end radii. With a ridge on
  less than 60 % of it, it is two vessels at different depths joined through the blur: the audit proposes a `cut`.
  The 60 % was set on one in vivo scan, so on another kind of stack look at the proposed cuts before `--accept`.
- Reported without an edit: depth bridges and steep branches, junctions of 4 or more vessels, and every split,
  merge, split along the first flow (rule 2). Explain each one that stays.
- Look at every flagged place in its view, with the side view, before you trust a rule on a new network.

Artery and vein labels are given by position (`edits/labels.json`), so they survive a `dissolve` that renumbers
the trunks.

### 4. Place the openings and a first centerline (`04_geometry`)

This gives a first radius (the width at half the peak, read on the unsmoothed image from rays within 15° of the
slice plane, since the microscope blurs along depth; the distance to the wall is taken within each slice, so flat
trunks are not cut to their depth), smooths the paths, keeps walls apart and turns open ends square to their face. Wide
vessels that meet a face at an angle get a short square section. It takes a few minutes on InVivo1.

### 5. Labels, first flow and one diameter per segment (`05_labels`, `06_flow`, `08_diameters`)

The diameter fit needs flow directions, so it needs a first 1D flow, which needs arteriole and venule labels.

- **Labels.** Step 05 lists the large-vessel trees (D ≥ 7.5 µm, `work/trees.json`, stage flags "tree k"). Put the
  calls in `edits/labels.json` as points: `{"frame": "model", "dmin": 7.5, "points": [{"at": [x, y, z], "label": "V",
  "why": "..."}]}`. A point labels the whole tree nearest to it. Use a figure that marks them when there is one
  (BG1-2: the authors' Fig 1e). Without one, use size and connections, and mark the labels as your own call: the
  widest trunk with many tributaries and trunks that rise from the deep face are venules; trunks that enter from the
  pial side and taper with depth are arterioles.
- **Pin the labels.** A point labels a whole tree of vessels at least `dmin` wide, so when the diameters change
  (a new width method, another `dmin`), a tree can split or grow and the same points label other vessels. Once the
  labels are right, run `python -m pipeline.steps.s05_labels CASE --pin`: it writes `edits/labels_pinned.json`, every
  labelled segment as points 2 µm apart. From then on step 05 labels by position only, whatever the diameters: a
  segment takes the label whose pinned line it follows (60 % of its points within 3 µm, or 0.75 D). The stage notes
  say how many segments the points and trees would label differently; check those. `--repin` labels from points and
  trees again and pins the result. Delete the file to go back.
- **First flow.** Poiseuille flow in every segment, the Pries 1992 viscosity at 35% hematocrit, mass conserved at
  every junction, opening pressures fitted so that speeds approach size-based targets with arterioles feeding and
  venules draining. It is for directions only.
- **Diameters.** Step 08 straightens every segment and reads its width on the unsmoothed image, at half the peak
  (the brightest place near the centerline, not its median), from rays within 15° of the slice plane, because the
  microscope blurs along depth. Both sides are read and averaged, so a centerline a little off the middle does not
  change it. On synthetic tubes of known width this reads true; the old reader was 0 to 11 % wide, and the retina
  no. 2 model as a whole about 8 %. Widths in the slice plane suit a stack whose slice spacing is not measured. It then fits all segments at once: each reading weighed by how
  long and how steady it is, arteries never widening at a split and veins never narrowing at a merge, parent³ ≈ sum
  of children³. The smallest diameter allowed is 3.2 µm for capillaries and 4 µm for arteries and veins. The stage
  flags segments where the fit and the image differ by more than 30%: look at each (rule 3).
  A width read from one side makes every vessel too thin that is deeper than wide: surface veins, pressed flat to
  100 × 15 µm, and many diving vessels. So vessels over about 5 µm get the diameter of the circle with the area of their
  whole cross-section, without the smear along the depth of the stack (step 08, `pipeline/lumen.py`).
  A wide vessel that stops where two sections of the block do not line up is joined to the one that it faces (step 03).
- **Check the diameters against the raw stack.** `python tools/diameters.py CASE --stack TIFFS [--stage 12_model]`
  cuts the raw slices square to every segment, reads the lumen at half brightness, takes off the smear along depth
  (read from the capillaries that run within a slice) and prints model / image ratios by kind (diving, level, depth)
  and size. It writes `work/review/diameters.json`, the segments that are off the most first. Run it on a raw stack
  before you trust a diameter method on new data; on the 1 mm³ Kim lab box, vessels over 5 µm read 0.96 to 1.02.

### 6. Final centerlines and their checks (`09_centerlines`, `10_checks`)

Step 09 decides which vessels run straight through each junction, moves everything to the model frame, and smooths
all vessels together with four aims: stay on the image axis, keep walls 3.3 µm apart, meet faces squarely,
and never bend tighter than the vessel allows.

The aim is 3.3 µm and not the 3 µm of rule 12 because the `.mvcad` keeps about every third point of a centerline, which
cuts bends a little short. The smoothing starts at 1.3 µm and widens the gap once the bends have settled: the full
push from the start folded a tight loop. On an InVivo1 rebuild this took the places under 3 µm from 88 to 1, with
the same Euler number and the tightest bend at 1.65.

The engine keeps a wide vessel wide for a stretch past the junction where it narrows (up to 9 times the step in radius), so a
kink there folds the wall even when the thin vessel alone could take it. Steps 09 and 10 use that radius. What lies inside
the trunk a branch starts in does not count. Cusps that are left are redrawn as an even bend (log: `kinks left by the
smoothing`), a short piece whose width steps too steeply for the wall takes a width nearer to its neighbour's (log: `short
pieces`), and a loop whose sides stay closer than 3 µm loses one link. Wide vessels hold their place in the image; the
small ones beside them give way.

Step 10 then checks:

- **Bends.** Fix every bend whose radius is under 1.3 times the vessel radius.
- **Loops.** Decide on every loop with a hole under 3.5 µm: either drop the link, if the image shows two walls
  touching (`edits/drop_links.json`, then rerun 09; `--mend` is enough), or keep it and lower the rounding there
  (`edits/roundings.json`, read by step 12). Name each link by both ends and its length, so that the entry cannot hit
  another vessel after a rebuild: `{"frame": "model", "links": [{"ends": [[x, y, z], [x, y, z]], "length_um": 9.5}]}`.
  Step 09 cuts the link whose ends both lie within 4 µm and whose length is within 20 % (or 3 µm). An old entry with
  only `"at"` (the middle of the link) still works, but only on a link under 25 µm. Entries that match nothing are
  logged and counted in the stage (`drop_links_unused`): fix or remove them.
- **Clearance.** Every place where two vessels are closer than 3 µm, wall to wall (rule 12), closest first, in
  `checks.json` (`close`) and `views/check_*`. The start of a fork does not count. Step 09 has already pushed the
  vessels apart, so what is left is usually a false connection, one vessel drawn twice, or two branches that leave a
  junction side by side: look at the image and fix the
  graph (`uncross`, `cut` or `delete`). If both vessels are real, draw one of them a little to the side (`cut` it and add
  a `line`). Rerun from 03. `verify` measures the clearance again on the finished model.
- **Free ends.** A vessel end inside the box that is no opening and meets no other vessel (a stub left by a
  dropped link, for example) fails step 10: the Euler number cannot see one. Cases built before kit 0.5 that still
  hold a dead end now stop here. Fix the graph and rerun from 03.
- **One lumen drawn twice.** Step 09 pushes vessels 3 µm apart, so two centerlines drawn in one lumen end up apart
  and the clearance check no longer sees them. Step 10 cuts the mask square to every segment (junction ends left
  out) and measures how far the centerline sits from the middle of its lumen. A segment more than a quarter of its
  diameter off the middle, at half its stations or more, is listed (`checks.json`, `doubled`, with a view each) when a
  second centerline runs through the same lumen on the other side, or when it is part of a small loop. Where the cut
  runs into a neighbouring vessel at most stations, a segment that is off the middle at the stations left and has a
  second centerline alongside is listed as `unclear`, last. Look at each
  on the slices. If it is one vessel, delete one copy and rerun from 03. If it is two real vessels, keep them and say
  so. The shares were set on retina no. 2. The list does not stop the run, and `verify` shows it as a LOOK.
- **Image review list.** Short face branches that the face rule of step 03 would not take as openings, two openings
  on one vessel end, and depth links without signal, each with a view and a stage flag (`checks.json`, `review`). They
  do not stop the run: look at each one on the slices.
- **Room between openings** and the **Euler number** the mesh must have (below).

### 7. Give the openings room (`11_spread`)

Moves the smaller vessel of each pair whose pressure patches (rim + 2 µm) would meet, and fades the shift out along
that vessel. The rims are computed from the round, flush openings the engine cuts, so no mesh build is needed first.

### 8. The model and the mesh (`12_model`, `node mvcad.mjs build`)

Step 12 writes `model/<name>.mvcad` (one curve per through-vessel, one diameter per segment, openings named
`Opening N`, vessel orders A1-A5 / V1-V5 at 8, 12, 17 and 24 µm, junction rounding 6 = 3 µm radius) and sets `model`
in `case.json`. `--coarse 1.1` builds a light mesh for the viewer in seconds.

```bash
node mvcad.mjs info cases/MyNet/model/MyNet.mvcad
node mvcad.mjs check cases/MyNet
node mvcad.mjs build cases/MyNet --background         # full mesh, Tecplot .dat, openings CSV into model/full/
```

The whole BG1-2 mesh takes about 90 seconds. A size of 0.38 gives a mean side of 0.389 µm; InVivo1 needed 0.385
because 0.38 left one 19.7° triangle in a crotch. `node mvcad.mjs network build PROJECT OUT --size 0.385 --spots`
lists the places where the smoothed wall sits off the ideal tube surface.

Rules the engine follows:

- A curve is a vessel, and a point shared by two curves is a junction.
- The diameter on a node belongs to the span that ends at that node. The first node has none.
- An end is open only if it lies exactly on a box face, within 0.000001 µm.
- A point named `Opening 12` becomes opening 12. Others are numbered in curve order.
- Rounding is given as a diameter at the junction, so 6 means a 3 µm radius.
- The box is `[0, domain.max]`. The case.json domain wins over the project's own box.
- The result is a mesh. There is no STEP file for a whole network.

## Check every vessel on its raw slices

The mask, the skeleton and the audits all work on the mask. A vessel that the mask made up (a wall bump, a speck, a
blurred crossing) looks fine to all of them, and the human then finds it in the viewer. So before you show a stage to
the human, and again before the full build, look at every vessel on the source slices yourself:

```bash
python tools/slice_review.py CASE                  # pictures of every vessel not decided yet, doubtful ones first
python tools/slice_review.py CASE --decide 220 remove "slices 30-34: no lumen between the vessel and the top face"
python tools/slice_review.py CASE --decide 221 correct "a crossing: cut in edits/31_review.json"
python tools/slice_review.py CASE --decide 156 keep "lumen clear down to the face" --decide 157 keep "clear"
```

`--decide` can be given many times in one call; that is much quicker than one call per vessel.

Each picture shows the vessel (yellow) over the raw image at its own depth, with two side views to scale, and its ends:
green a junction, blue an opening, red a free end. The pictures are in `work/slice_review/<stage>/`: `sheet_NN.png`
holds several at a time, `seg_<id>.png` one vessel. Look at every one. What to look for:

- **Keep** only when a lumen runs under the whole yellow line, at about its width, in the top view and in both side
  views.
- **Remove** a vessel with no lumen of its own: a short branch to a face that is only a bump on its parent's wall, a
  line over dark tissue, a stub. The tool writes the delete into `edits/NN_slice_review.json`; rebuild from step 03
  after the last decision.
- **Correct** a vessel that is real but wrong: it jumps to a neighbor, two vessels that cross are joined, it stops short
  of where the lumen goes, the wrong width. Make the edit (table in [Resolving flags](#resolving-flags)), name it in the
  note, rebuild.
- An opening must show its vessel's lumen reaching the face. Where the image ends before the face, the lumen must reach
  the image's edge.

The numbers in `index.json` (share of the line on pixels that are bright for their depth, contrast against the tissue around it, short face
branches, free ends) only choose the order. A vessel with good numbers can still be wrong, so look at all of them.
A decision follows its vessel through rebuilds while the vessel stays where it is (middle within 3 µm, length within
20 %); a vessel that changed is shown again. `status` lists the review until every vessel of the latest stage is
decided, and `verify` reports it (LOOK until then).

## The review loop with the viewer

`node mvcad.mjs serve cases/MyNet` starts the viewer on the human's computer. The left panel shows the in vivo
reference (the mask surface and the slice slider from step 01); the right panel shows the stages as they finish.

- Every step writes its stage as it runs (`running`, then `done` or `failed` with the error), with stats and notes.
- The audit and the checks write one view per flagged place (`views/audit_now_*`, `views/check_*`; views of
  accepted rounds are kept as `views/audit_<edit file>_*`): a camera on the place, the stage on the right, the mask
  on the left, and a note saying what to judge. Add your own views for anything else the human should see (a
  diameter jump, a vessel near a face, a removed dead end), with `tools/mvcad_case.py` `focus_view`.
- The human presses *Flags* and clicks on what looks wrong, with or without a note.

### Resolving flags

`node mvcad.mjs flags CASE` prints every open flag of `review/flags.json` with its number and marks them as seen. `#12`
in a note or a reply refers to flag 12, and the listing prints what that flag says; read it, as the human often writes
"same as #3". Tell the human when you start on one, with `node mvcad.mjs flags CASE --working 12`: the viewer shows it
on the flag. For each one:

1. **Go to the place.** Read the note, the segment, the nearest junction and the slice. Look at the image there: a few
   slices of `reference/stack/` on both sides, and `work/image.npy` or `mask.npy` along depth. If the flag was made on
   an earlier stage, its segment id belongs to that stage's file.
2. **Decide what is wrong** and make the smallest change that fixes the cause:

   | What the human sees | Change |
   | --- | --- |
   | Two vessels joined that only cross | `uncross`, or `cut` for a link between them (`edits/NN_review.json`) |
   | A + junction or a blob | `dissolve` |
   | A vessel that is not in the image, or a stub to a face | `delete` or `cutbranch` |
   | A missing vessel or a gap | `trace` along the bright path, or `line` |
   | Too wide or too narrow | Look at the reading of step 08 there; usually a wrong junction or label nearby, so fix that first |
   | Artery and vein swapped | `edits/labels.json` |
   | A small loop, or a junction that is too fat | `edits/drop_links.json`, `edits/roundings.json` |
   | Two vessels too close | See Clearance in [step 6](#6-final-centerlines-and-their-checks-09_centerlines-10_checks) |
   | Two openings too close | `--need` and `--len` of step 11 |
   | A kink or a sharp bend | Usually a wrong path: `cut` it and `trace` the real one |
   | A wrong box or mesh size | That is the human's to set, in the Domain panel. Say so in the answer |

   Put the flag's id in the edit's `why`. The position is in the model frame, so it goes into the edit as it is.
   A tight bend, two vessels closer than 3 µm, a new entry in `drop_links.json` or a changed diameter in a finished network does not need the
   whole step 09: `python -m pipeline.steps.s09_centerlines CASE --mend` smooths only the places that step 10 lists (`--mend-at places.json`
   adds more) and leaves the rest as it is. Then steps 10 to 12.
3. **Rebuild** from the step that reads the change (graph edits: 03; labels: 05; `drop_links`: 09; `roundings`: 12), to 12:
   `python pipeline/run.py CASE --from 03`. Read the log: an edit that found nothing to act on is listed in
   `failed_edits`. Check that no dead end or new piece appeared.
4. **Look** at the place again in the new stage, and make a view of it when the change is not obvious.
5. **Answer**, one flag at a time. When the fix was simple and straightforward and you looked at the result, resolve it
   yourself: `node mvcad.mjs flags CASE --resolve 12 "cut the bridge in edits/25_review.json"`. When you need the human
   (a question, two readings of the image, a change they should judge, or you left the model as it was), ask with
   `--reply 12 "..."`: the flag waits in their *Needs you* list until they reply or resolve it. Refer to other flags by
   number (`same cause as #3`).

**Edits by the human.** In the viewer's Edits section the human changes a diameter or removes a vessel. `flags` lists it
as an EDIT, and the change is already saved: a diameter in `edits/diameters.json` (step 08 uses it instead of the fitted
one), a removal as a `delete` in `edits/NN_human.json` (step 03). Keep what the human decided, and do the rest of the work:

- Rebuild from the step that the flag names, and check that the edit hit the right vessel (it goes by position). A
  removal next to a second centerline is refused (see the `delete` rule above) and shows in `failed_edits`: check
  which one the human meant on the slices, then move the point or add `"force": true`.
- After a removal, look at both ends. The flag names the segments that met the vessel there. Two of them are now one
  vessel, which gets one diameter; a vessel that lost its supply or its drain has to be joined, or removed too. Check the
  labels and the flow order (rule 2) around it.
- After a new diameter, check its neighbors: an arteriole does not widen at a split, a venule does not narrow at a merge.
- Say in the answer what you changed around it. If an edit cannot stay (a dead end, a broken flow order), do not drop it
  silently: say why and propose another way.
- An edit marked as taken back is no longer in the file: rebuild from the same step.

A flag often points at one case of a general fault. Look for the same shape elsewhere and say what you found.

## Checks and limits

A mesh that builds without errors can still be wrong, so run every check on the files you hand over:

```bash
node mvcad.mjs verify cases/MyNet      # after the full build; about 20 s for 7.6 million triangles
```

It reads the finished surface, the `.mvcad` and what steps 07, 10 and 11 left in `work/`, prints PASS, LOOK or FAIL for each
line of the table, and writes `model/full/verify.json`. FAIL: change the model and rebuild. LOOK: the check could not
run, or found something that is sometimes right (a filled loop, a crossing that was kept); look at it and explain it.
Report the numbers, and say plainly what was not checked.

| Check | Where in the kit | Limit | BG1-2 | InVivo1 |
| --- | --- | --- | --- | --- |
| Closed surface, all triangles facing one way | `verify` | Every inner side used twice, 0 wrong | 0 wrong | 0 wrong |
| Open sides only at openings | `verify` | Same nodes as the opening sets | Same | Same |
| Walls crossing each other | `verify` | 0 pairs | 0 of 121 million tested | 0 of 34 million |
| Triangle side | `verify`, engine summary (`build.log`) | Mean under 0.4056 µm | 0.389 µm | 0.394 µm |
| Triangle angles | `verify`, engine summary | Worst above 20° | 24.9° to 107.9° | 25.1° to 106.9° |
| Tecplot file equals the mesh | `verify` (the engine writes both from one mesh) | Same nodes and triangles | Same | Same |
| Bend radius over vessel radius | `10_checks` | Above 1.3 everywhere | 1.33 tightest | 1.35 |
| Small loops still open | `verify`: Euler number of the graph vs the mesh | Equal to the graph | 2 loops filled | −262 both |
| Vessels joined where they only cross | `07_audit` | 0 left; every remaining split, merge, split explained | not run | 103 fixed, 0 left |
| Dead ends inside the box | `03_graph` stats, `verify` | 0: every free end is an opening | 0 | 0 |
| Clearance between vessels | `10_checks`, `verify` | 3 µm wall to wall, except where they join | not measured | 106 places closer, 35 under 1.3 µm |
| Room around each opening | `10_checks`, `11_spread` | Rim + 2 µm, no overlaps | 2.0 µm, 0 overlaps | 0 overlaps, 4.1 µm |
| Openings flush and round | `verify` | Off the face by 0 | | radius max/min ≤ 1.10 |
| Centerline on image signal | `verify` (on the mask of step 01) | Far above a shifted copy | 99.1% against 35% | 98.6% against 41% |
| By eye, every flagged place | the viewer | No open flags | | one pass |

### The Euler number

This one number shows whether a loop closed or a wall tore. For a graph with V nodes (openings included), E
segments and b openings, the mesh should have:

```latex
\chi = 2(V - E) - b
```

Step 10 prints the graph's value; the engine prints the mesh's own value at the end of a build, and `verify` counts it
again and compares the two. Each unit of 2 above
the expected value is one loop whose hole filled in. Each unit of 2 below is an extra hole or bridge between walls.

BG1-2 has V 1,464, E 1,994 and b 242, so the graph gives −1,302. The mesh has −1,298, so two loops are filled: both
triangles of short vessels, 28 and 29 µm around, whose walls overlap across the middle. The wall is sound there,
but each place is one small pocket and not a ring. Always compare with the graph; comparing only with the previous
mesh hid this in BG1-2 v2.

### Look at it

Numbers miss what an eye sees in seconds. Before hand-over, make views of the widest vessels, all crotches of the
large veins and arteries, every opening pair closer than 5 µm, and any place the engine lists with `--spots`, and
ask the human to look. Mithun found the fold on a BG1-2 vein by looking.

## Worked examples

| | BG1-2 | InVivo1 | SSp1 | Synthetic (kit test) |
| --- | --- | --- | --- | --- |
| Source | Hernandez Fig 1 cortex, raw 2-photon stack, vessel channel every second page | Armaan's 36 segmented slices, 400 × 500 px, 8-bit masks, 11 grey levels | 1 mm³ cortex block (SSp) | `examples/synthetic`, soft mask with planted faults |
| Frame | 1 µm pixels (assumed, maybe 0.8% large), 1 µm slices | 1 µm pixels, 1.5 µm slices (inferred from vessel shape) | | 1 µm pixels, 1.5 µm slices |
| Box, µm | 580 × 377 × 580 | 420 × 70 × 520 | about 1000 per side | 220 × 64 × 260 |
| Network | 1,994 segments, 242 openings | 485 segments, 225 curves, 261 junctions, 186 openings, 29.3 mm, D 3.2 to 14.1 µm | 14,634 segments, 5,655 vessels, about 1 million centerline points | 14 segments, 10 openings |
| Mesh | 26.7 million triangles, mean side 0.389 µm | 7.6 million, mean side 0.394 µm, size 0.385 | | 53,596 at size 1.1 |
| Review | region by region by eye; crossing audit not run | crossing audit: 30 H bridges, 18 X junctions; + junction and blob audit: 4 blobs, 52 dissolved, 3 short branches to a face dropped; two rounds each | | audit finds both fused crossings and the blob in round 1, nothing in round 2 |
| Labels | from the authors' figure; 48 of 172 our own call | own call: widest trunk and the one from the deep face are venules, three trunks from the top face arterioles | | planted |
| Case in the kit | | `examples/armaan_invivo/` (case.json, the review edits, labels, the delivered model) | | `python examples/synthetic/run_synthetic.py` |

Lessons from each:

- **BG1-2.** The rework came from checking too little of the model, or checking against the last version instead of
  the target (see [Mistakes](#mistakes-made-before)). Still open there: two small capillary loops filled in the
  mesh; opening pressures and capillary flow directions are estimates; 48 labels are our own call; segment 751 is
  4.4 µm in the model and reads 7.9 µm in the image; the pixel size is assumed; the crossing audit has not been run
  (its stack is deeper and finer along depth, so there should be fewer false joins, but none were looked for).
- **InVivo1.** A thin stack fuses vessels at different depths, so the crossing and rule-11 audits are essential.
  23 short stubs (1.1 mm) that stop inside the stack were removed. Removing junctions left two short vessels that
  only dipped into the bottom face as pieces under 60 µm, which step 03 removes: 7 openings went. One 5-way junction
  on an arteriole was kept because parting it cut off a 98 µm capillary. 30 split-merge-split places remained, none
  with a crossing shape. Four openings were moved 0.3 to 2.4 µm for room. The model lumen is 83% of the mask volume
  (Dice 0.76), most of the difference a 1 µm shell at the wall, because diameters follow the half-maximum reading.
  The slice spacing is inferred: rebuild if the microscope's z-step is found.
- **SSp1.** The largest network so far. Stage files of that size (about a million points) must be compact JSON;
  the viewer and the engine are tested at that size.
- **Synthetic.** Run it first on a new computer: it takes about half a minute and checks the whole chain, including
  the crossing audit, against known truth (`work/evaluation.json`).

## Reference geometries: what CFD ready looks like

Before you start, look at these, and at the end measure yours the same way. They live in the lab's folders on the
lab PC; those are read only: copy a file out, never edit it in place.

| Geometry | What it is | Box, µm | Openings | Wall mesh | Run set-up |
| --- | --- | --- | --- | --- | --- |
| BG1-2 | Mouse cortex from a 2-photon stack, the network of this guide | 580 × 377 × 580 | 242 on all six faces, 3.2 to 32 µm | 26.7 million triangles, mean side 0.389 µm | xBC 7, grid 1440 × 937 × 1440. Not run yet |
| Geom2 | Small test network drawn in SolidWorks, 33 vessels | Mesh 286 × 20 × 295 inside a 300 × 37.5 × 300 domain | 2 on one face: an 18 µm inlet and a 20 µm outlet | 1.2 million, 0.400 µm | Lx 300, grid 768 × 97 × 768, xBC 2 (xBC 7 in the FP16 tests) |
| RN2 (RN2-9, RN2-10, RN2-12) | Mouse retina, superficial, intermediate and deep layers, built in CAD | 410 × 99.6 × 450 (452.4 in z for RN2-12) | 63: 35 inlets on Xmin, 22 outlets on Xmax, 3 pairs on the z faces, 6.5 to 22 µm | 6.35 million, 0.400 µm | Lx 410, grid 962 × 255 × 1056, xBC 2. The diabetic run reads `RN2-10_Mesh` |
| RN3-19 | Mouse retina, a second network, the same three layers | 450 × 99.9 × 450 | 54: 27 on Xmin, 25 on Xmax, 1 pair on the z faces, 6.5 to 22 µm | 8.0 million, 0.400 µm | z faces paired as in RN2, so xBC 2 |

What all of them share, and what yours must match:

- The wall is closed. Every inside edge belongs to exactly two triangles, no edge to three, and the only open edges
  are the rims of the openings.
- Every opening lies flat on a box face, cut square, with the vessel meeting the face straight. No vessel ends
  inside the box.
- All triangles face the same way, outward. The enclosed volume comes out positive in every one.
- The mean triangle side is about 0.40 µm, from the 0.4056 µm gmsh setting, and 99% of sides are under 0.49 µm.
- Coordinates are in µm with the box corner at 0, 0, 0. A face with openings is exactly at 0 or at the box length.
- Openings on a periodic face come in exact pairs. RN2's three openings on Zmin sit at the same x and y as its three
  on Zmax, and RN3's one pair does too. xBC 2 needs this.
- The centerline mesh is in the same frame as the wall, one `T3D2` set per vessel between junctions, with node and
  element numbers that run without gaps.
- Every opening is covered by a pressure patch, and every inlet that gets red cells has an injection row.

Where they differ, and which way to go:

- The retina boxes and Geom2 are thin slabs, under 110 µm in y, with openings on the x faces and z periodic, and
  they run with xBC 2. A cortex block has vessels leaving every face, so it needs xBC 7 as BG1-2 does. Do not copy a
  retina set-up for a brain block.
- Geom2 and the retina meshes came from CAD through gmsh, with `T3D2` line sets for the CAD edges and one triangle
  set per CAD face. BG1-2 has two triangle sets and no lines. The solver reads both kinds.
- The gmsh meshes have a few sliver triangles (worst angle 0.01° to 0.4°) and the lab ran RN2 and RN3 with them, so
  the 20° limit is our own bar, not a solver requirement.
- The Euler number is −20 for Geom2, −79 for RN2, −100 for RN3 and −1,298 for BG1-2. These say nothing on their
  own. Compare yours with your own graph.

## Mistakes made before

Most of the rework came from checking too little of the model, or from checking against the last version when the
target was something else.

| What went wrong | Why | Do this |
| --- | --- | --- |
| A vein folded into itself near its opening, at 7 places in all (BG1-2) | The bend radius was smaller than the vessel radius | Run `10_checks` before every mesh. Keep the ratio above 1.3 |
| A smoothed hairpin shrank and its legs swapped | Points were matched to the nearest place on the image axis | `09_centerlines` matches each point to its own place along the vessel and holds the junctions; do not change that |
| Large vessels looked jagged, like a ladder | Diameter followed every local reading | One diameter per segment, with a smooth change at the junction |
| A 3 µm rounding filled a small capillary loop | The rounding ball was wider than the hole | Use a 2 µm rounding diameter there (`edits/roundings.json`) |
| 7 loops too small for the image | Two walls touched in the threshold | Drop the link when the hole is under 3.5 µm and the image shows no gap |
| Two filled loops were missed | The Euler number was compared with the last mesh | Compare it with the graph |
| One crowded pair of openings was reported when there were seven | Only the pair that looked worst was checked | Measure every pair (`10_checks`) |
| Opening pressures jumped by 2.4 mmHg after moving one small vessel | The flow fit has several good solutions | For small changes keep the pressures and only recompute the flow |
| Opening numbers in a hand-over table were one too low | Numbers inside Python start at 0 | Number from 1 in every file you hand over, and check one opening by position |
| An arteriole trunk was joined to a capillary that passed over it, and 47 more places like it (InVivo1) | A thin stack fuses vessels at different depths in the mask, and the skeleton joins them | Run the crossing audit after the graph. Cut H bridges, part X junctions |
| Two branches left a venule at one point, and a blob joined seven vessels (InVivo1) | The skeleton puts a junction wherever the mask touches | Rule 11: dissolve every + junction and blob |
| A whole straight branch vanished from the skeleton (synthetic) | 3D thinning can delete a tube of constant cross-section | Step 02 checks for lost mask parts; watch `lost_mask_parts` |

Scripts stumble on small things too: write text files with `encoding='utf-8'`, or Windows picks another one; give
subprocess calls the full path of the program; quote paths with spaces.

## The work files

`work/model.npz` (or `model_spread.npz` after step 11) is the single source for the `.mvcad`, and through it for the
mesh. To change a vessel, change the input of the step that made it and rebuild. Work files are `.npz` without
pickles (`pipeline.common.load`); ragged lists are stored as `.data` and `.off`.

| File | Keys |
| --- | --- |
| `net.npz` | `node_id`, `node_xyz` (volume frame), `edge_a`, `edge_b`, `edge_P` (points per edge), `exit_node`, `exit_face`, `cuts`, `failed_edits` |
| `seg.npz` | segment graph: `a`, `b`, `P`, `s`, `r`, `L`, `D`, `Dh`, `lab`, `cls`, `curve`; node positions `X`; `open_node`, `open_num` |
| `model.npz` | model frame: `P`, `off` (curve c is `P[off[c]:off[c+1]]`), `runs` (curve, first point, last point, segment), `D`, `J` (junction, curve, point, kind), `open`, `open_xyz`, `open_face`, `box_min`, `box_max`, `cls`, `Dm` (image reading) |

Segments and openings count from 0 inside Python and from 1 in every delivered file.

## Not in the kit

These parts of the lab's old scripts were left out of the kit, on purpose or because they did not port cleanly:

- **Pressure decks, injection decks, the centerline mesh (`_CentMesh`) and the branch files.** Mithun asked for
  no decks for now. Their conventions are kept below for later.
- **The BG1-2 raw-stack evidence steps** (recentring on the raw image, contrast tests) and the missed-vessel
  extension along bright paths. The audit lists missed mask pieces instead; join real ones with `trace`.
- **Checks of the decks against the mesh.** `verify` checks the mesh itself.
- **Figure matching for labels** (registering the authors' figure to the model). Labels are points in
  `edits/labels.json`.

## For later: decks, lab units and solver facts

Not used by the kit yet. Kept so the next step does not have to be rediscovered.

### Final 1D flow and decks

The final 1D flow sets the opening pressures, the inlet list, the injection timing and the direction of every
branch. Run it again after any change to the mesh or the centerlines, because all of these files carry positions
from them. It uses the same equations as step 06 (Poiseuille, Pries 1992 at 35% hematocrit, mass conserved), with
opening pressures fitted between 10 and 45 mmHg. After a small geometry change keep the existing pressures and only
recompute the flow; a refit can land on another equally good solution (2.4 mmHg moves on BG1-2).

| File | One row per | Notes |
| --- | --- | --- |
| `pressureBC_InputDeck.csv` | opening | A rectangle that reaches 2 µm past the rim, and one pressure. Columns `ID,Plane,Face,dim1_min,dim1_max,dim2_min,dim2_max,Pr` (NetworkCode_Cuda; the older RN2 Fortran deck allows x faces only) |
| `Injection_InputDeck.csv` | inlet | Centre sits 1.5 µm inside the box |
| `Injection_FreqDeck.csv` | inlet | Steps between cells, for 46 µm³ cells and dt 0.001 |
| `openings_1d_flow.csv` | opening | Pressure, flow and speed in plain units |

**Lab units:** length L* = 5.2 µm, speed 5 mm/s, plasma 1 cP, so one pressure unit is 0.9615 Pa. Solver faces are
Xmin 1, Ymin 2, Xmax 3, Ymax 4, Zmin 5, Zmax 6. The engine's `.surf` file numbers them Xmin, Xmax, Ymin, Ymax, Zmin,
Zmax from 1 to 6, so convert. `MyGeom_nondim.dat` (written by `build` when `Lstar_um` is set) divides coordinates by
L*.

### Centerline files

- `<name>_CentMesh`: one branch per segment between junctions, in line elements of about 1 µm, in µm. Each branch is
  one `*ELEMENT, type=T3D2, ELSET=BranchN` section. Node and element numbers run without gaps, and there are no
  `*ELSET` sections. Geom2 uses 0.2 µm elements and RN2/RN3 0.1 µm; the solver's readers accepted 1 µm.
- Branches are ordered A5 to A1, capillaries, V1 to V5, and each runs along the 1D flow. Orders change at 8, 12, 17
  and 24 µm.
- `Branch_InputDeck.csv`: `trimStart` and `trimEnd` are shares of the branch cut off at each end, back to the wall of
  the vessel it meets. They are 0 at openings and together at most 60%; cap them so a short branch keeps wall points
  (BG1-2 branch 978 has 0.1 at both ends). `flowFrac` is where the flow face sits.
- `post_input3d.dat11`: the switches. Time-averaged Eulerian fields are off, because that file would be 187 GB at
  NX 1440.
- `Branch_Map.csv`: what each branch is, with its 1D flow and pressure. Read results next to this table.

### Solver facts (NetworkCode_Cuda, read 13-14 Dec 2026; BG1-2 not run in the solver yet)

- In `input3d.dat11`: Lx, Lstar 5.2, dt 0.001, xBC 7, RBC use and injection on, mesh name. Set CenterlineData.bin to
  1 on the first run, and again whenever mesh, grid or trims change.
- In `params.h`: NX, NY and NZ for the grid. `Nrbc` is 750; BG1-2 needs about 25,500 at 35% hematocrit.
- A note in the code says the Stokes solver is validated for xBC 2 and 4. This kind of network needs xBC 7.
- The code writes its own `MyGeom.dat` in the run folder, so keep yours elsewhere.
- The flow-rate face is always parallel to y. Steep vessels read low: 110 of 1,994 BG1-2 branches are more than 20%
  off.
- Near trimmed junctions the code gives wall points to a vessel farther away, 18.5% of the wall area on BG1-2. This
  affects branch averages of wall shear stress. A patch that brings it to 0.15% was tested outside the solver and is
  not applied.

### Hand-over

The hand-over folder holds one set only: move an older set elsewhere before writing a new one, so files of two
versions never mix. Give it a `README.md` that says what each file is, what was checked and what was not. Keep image
and model pictures on the same camera, scale and region, and draw nothing from the model into the image panel.
