# The case folder

A case is one geometry being built. It is a plain folder, by default `cases/<name>/`, and it is the only thing
the agent, the CLI and the viewer share: the agent writes stages, references and views into it, the viewer
shows them and writes the human's flags and domain settings back, and the CLI builds the final model
from it. Nothing else is shared, so any agent in any language can take part by reading and writing these files.

- All lengths are in **µm**, in the **model frame** (the frame the solver uses, set in `case.json`).
- Paths inside case files are relative: to the case folder for `case.json`, to `stages/` for a stage `file`,
  to `reference/` for a reference `file`. They must stay inside the case folder.
- Write JSON atomically (write a temporary file in the same folder, then rename it over the old one), and keep
  fields you do not know: other tools may have added them. `tools/mvcad_case.py` does both for Python.
- `node mvcad.mjs check <case>` validates everything below and says what is wrong in plain words.

```
<case>/
  case.json
  reference/
    references.json     list of reference items shown on the left panel
    *.stl | *.glb       surfaces in the model frame
    stack/              slice images as PNG (8-bit gray), stack.json describes them
  stages/
    stages.json         ordered pipeline stages, status, file, stats
    <id>.json           stage data
  views/
    <id>.json           declarative extra views the agent made
    <id>/index.html     optional custom page (may import /viewer/lib/*.js)
  review/
    flags.json          written by the viewer; read and answered by the agent
    board.json          what the agent is doing now, shown in the viewer
  edits/                corrections by the agent and by the human (NN_human.json, diameters.json), read by the
                        pipeline (docs/HOW_TO_BUILD_GEOMETRY.md)
    diving.json         the diving vessels, for the viewer
  work/                 the pipeline's own files
  model/
    <name>.mvcad        project the full build uses
    full/               background full-fidelity build output + build_status.json + verify.json
```

`node mvcad.mjs init <case> [--name N] [--model FILE.mvcad]` makes this skeleton with empty lists.

## case.json

```json
{
  "schema": 1,
  "name": "InVivo1",
  "description": "free text",
  "units": "um",
  "domain": { "min": [0, 0, 0], "max": [420, 70, 520] },
  "Lstar_um": 5.2,
  "grid": { "dx_um": 0.4, "N": [1050, 176, 1300] },
  "mesh": { "size_um": 0.385 },
  "frame": { "note": "x = col+10.5, y = slice*1.5+9, z = 509.5-row", "image_to_model": [[1,0,0,10.5],[0,0,1.5,9],[0,-1,0,509.5]] },
  "model": "model/InVivo1.mvcad"
}
```

| Field | Meaning |
| --- | --- |
| `schema` | Always 1. |
| `name` | Name of the geometry. The solver mesh is called `<name>_Mesh` (lab rule 10). |
| `units` | Always `"um"`. |
| `domain` | The computational box, µm. `null` until set. `min` must be `[0, 0, 0]`: the kernel cuts the network at 0 and at `max`, so the model frame has its origin at the box corner. y should be the shortest side (lab rule 7). |
| `Lstar_um` | Reference length L*, µm, or `null` until the human sets it. The full build writes `MyGeom_nondim.dat` = coordinates / L* only when it is set. |
| `grid` | Solver grid: cell size `dx_um` and grid counts `N`. `N` is the solver's NX, NY, NZ: dx = Lx / NX, Ly = (NY - 1) dx, Lz = NZ dx. The viewer's Domain panel takes Lx and the counts and computes the rest. Each side of the domain divided by `dx_um` must be a whole number; a wrong `N` is shown as a hint, not enforced. |
| `mesh.size_um` | Mean triangle side of the full build. The lab's maximum is 0.4056 µm (lab rule 8). The mean side comes out a little above this value, so 0.38-0.385 is typical; a new case starts at 0.385. |
| `frame` | How image pixels map to the model: `image_to_model` is 3 x 4, applied to `[col, row, slice, 1]`. Should be a rotation, not a mirror (determinant +1). |
| `model` | The `.mvcad` project the full build uses, relative to the case folder. |
| `output_dir` | Optional. Folder the full build saves the model in: relative to the case folder, or a full path. Default `model/full`. Set by the human in the Build panel; `build --out DIR` overrides it for one run. `build_status.json` and `build.log` always stay in `model/full`. |

`domain`, `Lstar_um`, `grid` and `mesh.size_um` are edited by the human in the viewer's Domain panel
(`PUT /api/case`). Read them back before each build; do not overwrite them with your own values once a human has
set them.

### Which domain wins

**The domain in case.json wins.** It is what the human set in the Domain panel. The kernel opens a vessel end only
where it lies exactly on a face of the project's box, so the `.mvcad` has to be made for that same box: its
bounding box must be `0..domain.max`. If they differ, `check` reports an error and `build` refuses to run,
with both boxes in the message. Rebuild the `.mvcad` for the case domain (vessel ends flush with the new faces,
lab rule 5), or ask the human to set the domain back. The build never silently uses the project's box instead.

## stages/stages.json

```json
{ "stages": [
  { "id": "01_skeleton", "title": "Centerline extraction", "kind": "centerlines", "file": "01_skeleton.json",
    "status": "done", "updated": "2026-12-19T23:00:00Z", "notes": "free text", "stats": { "segments": 1200 } }
] }
```

- `id`: letters, digits, `_ . -`; unique. Number them in build order (`01_...`, `02_...`).
- `status`: `pending` | `running` | `done` | `failed`.
- `file` is optional. A stage without one is a checklist-only step: the viewer ticks it off but has nothing to
  show. Keep files only for the steps worth looking at (centerline extraction, the graph, the audit, the final
  centerlines, the model); intermediate steps need no file.
- `role`: optional, `"comparison"` for a stage that is not part of this build (for example a model delivered
  earlier). The viewer lists it after the pipeline steps and never opens it by default. Give it a high id
  (`99_delivered`).
- `kind`: `centerlines` (graph with optional diameters), `points`, `mesh` (file is `.stl` or `.glb`), `image` (`.png`).
- The left panel lists the stages as a compact checklist; the right panel shows the selected stage. The default is the latest `done` stage that has a file.

### Centerline stage file (`kind: centerlines`)

```json
{
  "schema": 1,
  "points": [x0,y0,z0, x1,y1,z1, ...],
  "segments": [
    { "id": 17, "p": [i0, i1, i2], "d": 5.2, "label": "A", "flag": null }
  ],
  "junctions": [i, ...],
  "openings": [ { "p": i, "face": "xmin", "n": 12 } ]
}
```

- `points`: flat float array, µm.
- `segments[].p`: indices into `points`, in polyline order, at least two.
- `segments[].d`: diameter in µm, or `dp`: one diameter per point of `p`, or neither.
- `segments[].label`: `"A"` arteriole, `"V"` venule, `"C"` capillary, or `null`.
- `segments[].flag`: `null` or a short string such as `"crossing?"`; the viewer highlights flagged segments.
- `junctions` (optional): point indices where segments meet. A junction is a point index shared by segments.
- `openings` (optional): `p` point index, `face` one of `xmin xmax ymin ymax zmin zmax`, `n` the opening number.

Files can be large (a 1 mm³ cortex block has about 15,000 segments and a million points). Keep them as compact
JSON (no indentation, rounded coordinates); the viewer is built to stay fast at that size.

A `points` stage file is `{ "points": [x0, y0, z0, ...] }`.

## reference/references.json

```json
{ "items": [
  { "id": "mask_surface", "kind": "stl", "file": "mask_surface.stl", "label": "Reference STL", "opacity": 0.6 },
  { "id": "stack", "kind": "stack", "file": "stack/stack.json", "label": "TIFF stack" }
] }
```

The left view shows these, in green unless an item sets its own `color`. Surfaces are in the model frame.
Keep them light (a few hundred thousand
triangles); they are for looking, not for measuring.

### reference/<id>/tiles.json (big stacks)

At about 1 mm³ a whole-box surface within that budget loses the capillaries, so step 01 also writes the full-detail
surface in tiles (`mc.write_mask_tiles`): item `{ "id": "mask_tiles", "kind": "tiles", "file": "mask_tiles/tiles.json" }`.

```json
{ "tile_voxels": 124, "block_voxels": 2, "overview": "mask_surface", "max_slab_um": 150, "max_triangles": 6000000,
  "triangles": 17500000, "tiles": [ { "file": "t_0_0_0.glb", "min": [10, 10, 886], "max": [134, 134, 1010], "triangles": 31000 } ] }
```

The viewer loads tiles only while the Section view is on with a slab at most `max_slab_um` thick: the tiles the slab
cuts, nearest the view centre first, up to `max_triangles`. Meanwhile it hides the `overview` item.

### reference/stack/stack.json

```json
{ "count": 36, "width": 400, "height": 500, "files": ["z000.png", "..."],
  "slice_axis_model": "y", "image_to_model": [[1,0,0,10.5],[0,0,1.5,9],[0,-1,0,509.5]],
  "note": "pixel (col,row,slice) -> model µm via image_to_model (3x4, applied to [col,row,slice,1])" }
```

One 8-bit gray PNG per slice, `count` of them, all `width` x `height`. The viewer's slice slider uses these.
`threshold` (optional, 0-255, default 128) is the gray value where vessel starts in the viewer's *Binary* slice.
`mask_files` (optional) lists one black and white PNG per slice with the real vessel mask; *Binary* then shows those.

## views/<id>.json

A view the agent made for the human to look at, for example one per suspicious spot.

```json
{ "id": "spot_A", "title": "False junction at arteriole", "layout": "split",
  "left": { "source": "reference:mask_surface" }, "right": { "source": "stage:03_crossfix" },
  "camera": { "target": [232, 28, 197], "position": [232, -60, 197], "up": [0,0,1] },
  "clip": { "axis": "y", "center": 28, "thickness": 10 },
  "slice": { "index": 13 },
  "highlight": { "segments": [17, 18], "points": [[232.6, 28.1, 197.5]] },
  "notes": "markdown-ish free text shown beside the view" }
```

- `id` equals the file name without `.json`.
- `layout`: `split` (reference left, model right), `single` or `slice` (stack slice with the model cut).
- `source`: `stage:<id>` or `reference:<id>`, naming an existing stage or reference.
- `views/<id>/index.html` is an optional custom page. It may import the viewer's modules from `/viewer/lib/*.js`
  and read case files from `/case/...`.

## review/flags.json

Written by the viewer when the human plants a flag; read and answered by the agent, with `node mvcad.mjs flags <case>`,
`flags <case> --resolve ID "text"` and `flags <case> --reply ID "text"` (or `tools/mvcad_case.py flags` and `reply`).

```json
{ "flags": [
  { "id": "f_20261219T231500_ab12", "n": 7, "created": "ISO time", "author": "human",
    "status": "open",
    "position": [x, y, z], "panel": "model", "stage": "03_crossfix", "view": "overview", "segment": 17, "camera": {},
    "text": "this junction looks like a crossing",
    "replies": [ { "author": "agent", "created": "...", "text": "split it in edit 25_..." } ] }
] }
```

- `n`: the flag's number, 1, 2, 3, ... in the order the flags were made, shared by flags and edits. `#7` in a `text` or a
  reply refers to flag 7; the viewer links it and `flags <case>` prints what it says. Files from before kit 0.5 have no
  numbers: they are given in file order when the file is read, and kept with the next write.
- `status`: `open` | `addressed` | `wontfix` | `resolved`. `addressed` is the viewer's **Needs you**: the agent answered
  and waits for the human (the CLI also takes `needs_you` for it). `wontfix` ("kept as is") counts as resolved.
- The agent works on `open` flags. When the fix was simple and clear it adds a reply and sets `resolved` itself
  (`--resolve`); when it needs the human, it adds a reply with the question and sets `addressed` (`--reply`). The human
  resolves those, or replies, which makes the flag `open` again. Either side can reopen a resolved flag.
- `resolved` (ISO time) and `resolved_by` (`human` or `agent`) say who closed it; both go when the flag is reopened.
- `seen` and `working` (ISO times, both optional) show the human how far the agent is. `flags <case>` sets `seen` on the
  open flags it prints, `flags <case> --working ID` sets `working`, and a reply from the agent removes `working`. The
  viewer removes `seen` when the human replies or reopens the flag.
- `text` can be empty: a flag without a note means "check this place".
- `panel`: `model` | `reference` | `slice`, where the human clicked. `position` is in the model frame, µm; `segment` is an
  id in the file of `stage`. `clip` and `slice` (`{axis, index}`, index from 0) say what they were looking at.
- `edit` marks an edit the human made in the viewer's Edits section: `{op, d, was, ends, changed, file, undone}`. `op` is
  `diameter` (new diameter `d`, µm) or `remove` (`ends`: where the vessel ended and the segments that met it there,
  `[{at, segments, opening?}]`). The change itself is already in `file`, which the pipeline reads on every rebuild; the
  flag tells the agent. `undone` (ISO time) means that the human took it back.
- Cases made before kit 0.3 have the same list in `review/comments.json` as `{"comments": [...]}`. It is read when
  there is no `flags.json`, and moves there with the first change.

## review/slice_review.json

Written by `tools/slice_review.py`: the agent's decision on each vessel after looking at it on the raw slices.

```json
{ "decisions": [
    { "stage": "09_centerlines", "segment": 220, "decision": "remove", "note": "no lumen reaches the face",
      "by": "agent", "at": "ISO time", "mid": [x, y, z], "length_um": 14.2, "d_um": 3.1,
      "edit": "edits/31_slice_review.json" } ],
  "progress": { "stage": "12_model", "stage_updated": "ISO time", "checked": "ISO time", "vessels": 77, "decided": 70,
                "keep": 64, "correct": 3, "remove": 3, "doubtful_open": 2 } }
```

- `decision`: `keep` | `correct` | `remove`. `remove` also writes a whole-vessel `delete` at `mid` into `edit`.
- A decision applies to the vessel of any stage whose middle (`mid`, half its length along the line) lies within 3 µm
  and whose length differs by at most 20 % (3 µm for short ones). The newest one wins.
- `progress` is the count for the stage the tool last looked at; `status` and `verify` read it, and treat it as out of
  date when that stage has changed since (`stage_updated`).

## review/board.json

`{ "text": "Rebuilding from step 03. About 8 minutes.", "updated": "ISO time" }`. The agent's message board: one short text
(at most 200 characters) about what it is doing now, written with `node mvcad.mjs say <case> "text"`. The viewer shows it
below Section view with its age. An empty text clears it.

## edits/diving.json

The diving vessels: the penetrating arterioles and ascending venules that run down from the brain surface. Written by the
agent, optional. The viewer shows them with *Color* set to *Diving vessels (others faded)*; the pipeline does not use it.

```json
{ "frame": "model", "note": "free text", "vessels": [
  { "name": "A1", "type": "A", "path": [[120, 80, 500], [121, 82, 488], [121, 85, 470]], "why": "leaves the pial arteriole" },
  { "name": "V1", "type": "V", "path": [[210, 95, 498], [208, 96, 480]], "why": "drains into the pial vein" }
] }
```

- `name`: short, drawn at the top end of the vessel. `why`: the evidence in a few words, shown for a clicked vessel.
- `type`: `"A"` arteriole, `"V"` venule, or `null` when it is not decided yet.
- `path`: points on the middle line of the vessel from the surface down, µm, in the model frame. Points up to 20 µm apart
  follow the bends; at 30 µm a few short pieces can be missed.
- Vessels are given by position because segment ids change at every rebuild. A segment belongs to a vessel when at least
  70 % of its length lies near the path (within 5 µm, or 0.6 of its diameter if that is more) and runs along it, or when
  it closes a gap between two such pieces. Branches that only start there stay out. The legend names the vessels that
  are not found.

## edits/trunks.json

Middle lines of wide vessels that a reviewer traced in the images, from the surface vessels to the ones that dive from them.
Optional; read by step 03 after all `NN_*.json` edits (`pipeline/trunks.py`). Useful for stacks that are blurred along depth,
where a wide vessel gets rings and second lines in its blur and capillaries that only pass behind it are wired to it.

```json
{ "frame": "model", "vessels": [
  { "name": "sV2", "type": "V", "path": [[986, 96, 898], [975, 77, 903], [960, 60, 905]] },
  { "name": "V3", "type": "V", "path": [[984, 96, 898], [984, 105, 893], [978, 119, 884]] }
] }
```

- Order: a vessel comes after the one it branches from. A path that starts inside an earlier vessel hangs on it, also when
  one of the two has no type; an artery (`"A"`) and a vein (`"V"`) are never joined. `type` may be `null`.
- `"apart": ["V4"]` (optional): names of vessels in this file that this one is never joined to, whatever the types. For a
  capillary that turns back in front of a wide vessel: trace the capillary there and keep it apart.
- `path`: points on the middle line, µm, model frame, up to 20 µm apart. The step moves the line to the middle of the lumen.
  A path that ends within 8 µm of the image border is led on to it and becomes an opening.
- What the graph has inside the lumen of such a vessel, or in its blur, is taken out. Side branches are hung on the new line at
  least 8 µm apart. A link that the image does not show goes, unless a vessel would end there. The log line
  "vessels drawn by hand" counts all of it.
- Step 08 reads the width of such a vessel along its whole line (`pipeline/widths.py`): from the first point of the path to the last
  it only gets narrower, so draw a path from the surface outwards. A path that starts at no other vessel may also run the other
  way. The log lists every vessel with its widths, and the places where the image shows it wider farther out ("LOOK"). An entry in
  `edits/diameters.json` still wins on its one segment; do not put one on a traced vessel unless the human asks for it.
- A path that stops in the tissue, neither at the image border nor on another vessel, leaves a dead end after its last branch,
  and the clean-up takes that piece out again. The log names these ("stop in the tissue"): lead the path on to the next junction.

## edits/widen.json

Makes arterioles and venules wider than the image shows them, for tissue that shrank or lost its blood pressure before it was imaged.
Only when the human asks for it; say in `why` what was asked and which published widths were aimed at. Optional; the last thing
step 08 does with the diameters, after `edits/diameters.json`.

```json
{ "why": "...", "curve": { "A": [[0, 0], [8, 15.86]], "V": [[0, 0], [8, 13.73], [12, 20.93]] }, "from_um": 6.5, "same": 0.7 }
```

- `curve`: per `type` of `edits/trunks.json`, points [imaged diameter, new diameter] in µm, with straight lines between them; beyond
  the last point a vessel gains as many µm as there. Let the line rise everywhere, so that a vessel that narrows on its way
  down still does.
- `from_um`, `same` (optional): a vessel that is not in `trunks.json` is widened too where it carries such a vessel on: it meets it and is
  at least `from_um` µm and `same` times as wide in the image, and leads on to another such vessel or an opening. Side branches,
  capillaries and wide pieces that end among capillaries stay as they are.
- Afterwards run steps 09 to 12 in full, or `s09_centerlines CASE --mend` and 10 to 12 to keep the shapes that the vessels have:
  the vessels beside a wider one move out of its way.

## model/full/build_status.json

Written by `node mvcad.mjs build <case>` at every step; the viewer polls it.

```json
{ "state": "done", "started": "...", "finished": "...", "pid": 1234,
  "log": "model/full/build.log",
  "outputs": { "tecplot": "model/full/MyGeom.dat", "tecplot_nondim": "model/full/MyGeom_nondim.dat",
               "mesh": "model/full/InVivo1_Mesh", "surf": "model/full/InVivo1.surf",
               "openings": "model/full/InVivo1_openings.csv" },
  "summary": { "triangles": 7585620, "openings": 186, "pieces": 17, "euler": -262, "meanSide": 0.394, "...": "" },
  "input": { "model": "model/InVivo1.mvcad", "domain": {}, "Lstar_um": 5.2, "size_um": 0.385, "output_dir": "model/full" },
  "step": "done",
  "error": null }
```

- `state`: `idle` | `running` | `done` | `failed`. `step` is the latest progress line while running.
- `summary` is the last JSON line of the kernel: vessels, joints, openings, connected pieces, triangles, mean
  and longest side, angle range, distance off the ideal wall, Euler number, seconds.
- Outputs, all in µm unless named nondim:
  - `<name>_Mesh`: solver wall mesh, Abaqus-style text, one `ELSET=SurfaceN` per connected piece, one node set
    per opening (`OpeningN_<face>`).
  - `MyGeom.dat`: the same mesh as Tecplot (FEPOINT triangles).
  - `MyGeom_nondim.dat`: `MyGeom.dat` with coordinates divided by `Lstar_um`; only when L* is set.
  - `<name>.surf`: binary mesh (see `save` in `engine/network.cpp`).
  - `<name>_openings.csv`: every opening: number, face, centre, diameter, area, piece, ring nodes.
- Output paths are relative to the case folder when the output folder is inside it, else full paths.
- `node mvcad.mjs verify <case>` checks the result and writes `model/full/verify.json`: `state` (`passed`, `look`,
  `failed`), `checks` (`{name, result, value, limit}`, result `pass`, `look` or `fail`) and `not_checked`.
- A build removes the outputs of the previous build before it starts, so files left in `model/full` are never
  from an older model than `build_status.json` says.
