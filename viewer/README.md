# MVCAD review viewer

A local web page for reviewing a case while an agent builds it: the in vivo reference on the left,
the model's progress on the right, flags, section and slice views, the domain form
and the background full build. It needs only Node 22 or newer: no install, no build step.

```
node mvcad.mjs serve <case> [--port 5180] [--no-open]       # the usual way
node viewer/server.mjs <case> [--port 5180] [--no-open]     # the same server, directly
```

The server binds to `127.0.0.1` only, opens the default browser (unless `--no-open`), takes the next
free port if 5180 is busy, and stops with Ctrl+C. Everything the agent writes into the case folder shows
up live: the page listens for file changes and reloads only the piece that changed, keeping the camera.

## Layout

- **Title bar**: the case name (click to edit) and five buttons: *Stages*, *Flags*,
  *Edits*, *Domain*, *Build*. A button opens its section in the right panel; pressing it again closes the panel, and so does Esc or a click
  in empty space in a view (not while a flag note or domain values are typed but not saved). Badges
  show open flags and the build state.
- **Plot panel** (left), after Tecplot's Plot sidebar:
  - *View*: Side by side, In vivo reference, or Model. A flag is drawn in every
    panel, so a point picked in one view shows in the other. *Link cameras* (side by side only)
    moves both views together, and a dashed ring shows in one view where the mouse is in the other.
  - *Snap to orientation view*: X/Z, X/Y, Y/Z, isometric, Fit.
  - *View Controls*. *In-Vivo*: the TIFF slice (a slider picks the slice; *Binary* shows it
    in black and white, cut at the `threshold` in `stack.json`, instead of the raw gray values), the 3D raw STL mesh (a slider
    sets its opacity), or both.
    *MyModel*: Centerlines, Body, Flags (the human's flags and the orange marks on segments the agent flagged), and
    *Color* by label (A red, V blue, C grey, unlabelled slate), by diameter (viridis) or one colour per segment
    (good for seeing wrong connections). *Diving vessels* draws the vessels listed in `edits/diving.json` in their
    colour (A red, V blue, not decided yellow) with their names, in front of all others, which are faded.
  - *Section view*: clips all panels to an axis-aligned slab; sliders set its position and width, and
    along the stack axis it also moves the TIFF slice.
  - Every slider has step buttons on both sides: ‹ › move it one step (one slice, 1 µm of section position, 1 µm
    of width, 5 % opacity), « » ten steps. Holding a button repeats (`js/steppers.js`).
  - *Agent*: the agent's message board, what it is doing now and how long ago it said so
    (`review/board.json`, written with `node mvcad.mjs say <case> "text"`).
- **Workspace**: the in vivo reference (`reference/references.json`: STL/GLB surfaces, the stack as an
  image plane at the current slice) and the model (the selected stage). Centerlines are drawn exactly, as
  round lines with a dot at every junction; where two pass each other the one in front cuts a gap in the one behind.
  The body is a quick tube preview. Flagged segments are orange with a ring marker; segments highlighted by a
  view or with *Mark seg* are magenta. The numbers at the top of the model view switch stage. Each view has a
  scale bar.
- **Colours**: dark unless light is picked (the button at the right end of the status bar; kept in this browser).
  References are green unless `references.json` gives a `color`. With *Color* set to label, far vessels fade
  into the background so depth can be read. The fade goes away when zoomed in, in a section slab, for the
  diameter and segment colours, which carry a value, and with the diving vessels.

| Section | What it shows |
| --- | --- |
| **Pipeline stages** | The stage checklist (`stages/stages.json`); the eye shows a stage in the model panel. |
| **Flags** | Click the model, the reference or a slice: a flag goes there, the panel shows the point (position, segment, diameter, junction, image pixel) and an optional note opens beside it. Enter or *Save flag* keeps the flag (`review/flags.json`), with or without a note; Esc or another click lets it go. X/Y/Z can be typed (µm, model frame), like Tecplot's Probe At. Below is the list: every flag has a number (`#7`); `#7` in a note or reply is a link to flag 7. Filters: *All*, *Seen* (open flags the agent has read or works on), *Needs you* (the agent answered and waits for you) and *Resolved* (by you or by the agent), each with its count. Under *All* the resolved flags fold into a closed *Resolved* section at the bottom of the list; a link to one opens it. The model shows the flags of the filter (*All*: the unresolved ones). The check mark on each flag resolves it without opening it, and reopens a resolved one. Open a flag for the agent's replies, the reply box, Show and resolve / reopen. Yellow is open, light blue needs you. Four steps under each flag show how far it is: Seen, Working, Needs you, Resolved. While the panel is open the cursor is a flag. |
| **Edits** | Click a vessel, then type another diameter (*Apply* or Enter) or press *Remove vessel*. The model shows the change at once; the agent gets each edit as a flag (with the vessels that met a removed one) and rebuilds. Below is the list of edits with the same four steps as the flags, and *Undo*. |
| **Domain** | Set Lx (µm), L* (µm), Nx, Ny, Nz and the Lagrangian (surface) mesh size (µm). The Eulerian mesh follows as in the solver: dx = Lx / Nx, Ly = (Ny − 1) dx, Lz = Nz dx, shown in µm and non-dimensional (divided by L*). The box starts at 0 and is drawn live in both panels (orange). Save writes `case.json` (PUT /api/case). |
| **Build** | Pick the folder to save the model in (*Browse…* lists the folders on this computer; saved as `output_dir` in `case.json`), start the full build in the background (`node mvcad.mjs build <case> --background`), see its state, the outputs and the log. |

Side panels: drag an inner edge to resize, drag it to the window edge (or double-click it) to hide; Ctrl/⌘ B and Ctrl/⌘ Shift B toggle the left and right panels.

Mouse: left-drag orbits, right-drag pans, wheel zooms (to the cursor). With *Flags* open, a click (no drag) plants a flag and reads the point; with *Edits* open it picks a vessel; in the
other sections a click on the model does nothing, and a click on a planted flag opens it.
Keys: ← → (or ↑ ↓) move the slice / section, Shift for 5 steps, `f` fits, Esc leaves a text box, lets go of an unsaved flag, then closes the right panel.

**Reading a point.** Open *Flags* and click the model: the body is hit-tested analytically (or, with the body hidden, the nearest
centerline point within 9 px), giving the point, segment id, label, local diameter, junction, flag. With *Color* set to
the diving vessels these are hit first, and their name, type and evidence are shown too.
Click the reference: the surface or the stack plane (with pixel and intensity) and the nearest model
segment within 25 µm. Click a slice: the image pixel, intensity and nearest segment. A typed point gives the
nearest segment at any distance and the image pixel when the point is inside the stack.
A flag is saved with the stage, view, panel, segment and camera, and shows in every panel.

## The body preview (speed over exactness)

`lib/centerlines.js` lightly simplifies every polyline and sweeps a round tube along it, with one instanced
sphere per junction, end and sharp bend. It takes the finest of three detail levels (`DETAIL`) that stays
under 1 M triangles: 24 sides, 14 sides, or, for very big networks, one instanced 8-sided cylinder per
span (chord within 0.3 r, at most 10 r long). Diameters come from `d` or `dp` (per point; missing = 3 µm
shown). It is enough to see blobs, wrong junctions and wrong connections; it is not the CFD surface.

Centerlines go through every point of the stage file, one instanced quad per span, shaded in the shader (`buildLines`).
Their width is a few pixels and grows a little with the diameter; it is not the vessel's width. Above 100 k spans a
second set leaves out the points a straight line passes within 0.6 µm; it is drawn when that is less than a pixel, and
while the camera moves. On big networks (more than 1.5 M body triangles or 300 k spans) the body is hidden while the
camera moves.

Measured on the 15k-segment / 1.0 M-point synthetic case (`tests/viewer/make_large_case.mjs`), headless
Chrome with **SwiftShader (CPU rendering, no GPU)**: page ready in about 1 s (28.5 MB JSON: fetch 0.2 s,
parse 0.1 s, graph 0.08 s, lines 0.25 s, body 0.18 s), reading a point 18 ms (body) / 34 ms (lines). One
model view of 475 x 800 at twice the pixels, on the CPU renderer: 0.5 s while moving, 0.7 s lines, 1.1 s lines and body.
A real GPU is many times faster; those numbers are not measured here.

**Big cases (about 1 mm³).** The reference surface of the whole box has to be coarse to stay light, and then the
capillaries vanish from it. Step 01 therefore also writes the full surface in tiles (`reference/mask_tiles/`, kind
`tiles`, one GLB per 124 µm cube). Turn on *Section view* with a slab of at most 150 µm: the tiles the slab cuts load
(nearest the view centre first, at most 6 M triangles) and replace the coarse surface until the section is off.

## Case files the viewer reads

The contract is in `AGENTS.md` / the kit spec: `case.json`, `reference/references.json`,
`reference/stack/stack.json`, `stages/stages.json` + stage files, `views/<id>.json`,
`views/<id>/index.html`, `review/flags.json`, `edits/diving.json`, `model/full/build_status.json`. The viewer never writes
anything but `case.json` (Domain panel), `review/flags.json` (flags) and the human's edits in `edits/`, all atomically (temp file
+ rename) and without dropping fields it does not know.

### Extensions to the contract (all optional, all backwards compatible)

- **Reference items**: besides `stl`, `glb` and `stack`, also `gltf`, `centerlines` (a file in the
  centerline stage format, e.g. a skeleton from the image) and `points` (`{"points": [x,y,z,...]}`).
  Items take `color` and `opacity`.
- **Stage kinds**: `centerlines`, `points` (`{"points": [...]}`), `mesh` (`.stl`, `.glb`), `image`
  (a PNG shown in the model panel). A stage with `status: "pending"` or no `file` shows a waiting note.
  Default stage: the latest `done` stage with a file.
- **Views** (`views/<id>.json`):
  - `left.source` / `right.source`: `"reference"` (all visible items, default left), `"reference:<id>"`,
    `"stage"` (the selected stage, default right) or `"stage:<id>"` (selects that stage). A stage on
    the left compares two stages.
  - `layout`: `split`, `single` (model only), `slice` (opens the Slice page; `slice.index` and
    `highlight.points` centre it) or `page` (a custom page only).
  - `camera.height`: visible height in µm (orthographic zoom). Without it the zoom is kept.
  - `clip.on: false` turns the slab off while keeping its settings.
  - `page`: path of a custom page, filled in by the server when `views/<id>/index.html` exists.
    A folder with an `index.html` and no JSON is listed as a page view titled with its folder name.
- **Flags** written by the viewer also carry `clip` (the slab, when one was on), `slice`
  (`{axis, index}` for clicks on a slice or the stack) and `updated` (set by PATCH).

## Server API

All JSON. Errors are `{"error": "message"}` with a 4xx/5xx status.

| Method and path | |
| --- | --- |
| `GET /` , `GET /viewer/...` | the viewer and its modules (`/viewer/lib/*.js` for custom pages) |
| `GET /case/<path>` | any file of the case, read-only, with its MIME type (`.stl` model/stl, `.glb` model/gltf-binary, `.png`, `.json`, `.dat` text...). `..`, encoded `..`, backslashes and symlinks out of the case are refused. |
| `GET /api/info` | `{case_dir, case_folder, kit_root, watch, cli_available, node, platform}` |
| `GET /api/case` | `case.json` (404 if missing) |
| `PUT /api/case` | merge the given top-level keys into `case.json` (`grid` and `mesh` merge one level deeper), validate (domain max > min, L* > 0 or null, dx > 0, N whole > 0, mesh size > 0, units "um"), write atomically. 400 with `errors` when invalid. |
| `GET /api/stages` | `stages/stages.json`, or `{stages: [], missing: true}` |
| `GET /api/references` | `reference/references.json`, or `{items: [], missing: true}` |
| `GET /api/board` | `review/board.json`, or `{text: ""}` |
| `GET /api/diving` | `edits/diving.json`, or `{vessels: [], missing: true}` |
| `GET /api/flags` | `review/flags.json`, or `{flags: []}` |
| `POST /api/flags` | body `{text, position?, panel?, stage?, view?, segment?, camera?, ...}`; the server adds `id` (`f_YYYYMMDDTHHMMSS_xxxx`), `n` (the next flag number), `created`, `author` ("human"), `status` ("open"), `replies` ([]). 201 with the flag. |
| `GET /api/flags/:id` | one flag |
| `PATCH /api/flags/:id` | merge fields (e.g. `{status: "resolved"}`; `needs_you` means `addressed`); `reply: "text"` or `{text, author}` appends a reply. A change to resolved sets `resolved` and `resolved_by` (default `human`); reopening drops them. `id`, `n` and `created` cannot change. Unknown fields are kept. |
| `POST /api/edits` | body `{op: "diameter" \| "remove", stage, segment, position, d?, was?, label?, ends?}`; writes the edit for the pipeline (`edits/diameters.json` or `edits/NN_human.json`) and a flag with an `edit` (`docs/CASE_FORMAT.md`). 201 with the flag. |
| `DELETE /api/edits/:id` | takes the edit out of its file. The flag goes too, or stays with `edit.undone` when the agent has read it. |
| `GET /api/views` | `{views: [...], errors: [{file, error}]}`: every `views/*.json` (with `id`, `file`, `page`) plus page-only folders |
| `GET /api/folders?path=P` | `{path, parent, relative, sep, case_dir, folders, exists}`: the subfolder names of `P` (default the case folder; a relative `P` is taken from the case folder; a missing `P` lists its nearest existing parent). For the Build page's folder picker. |
| `GET /api/build` | `{status: <build_status.json or {state: "idle"}>, log_tail, cli_available, last_spawn}` |
| `POST /api/build` | runs `node <kit>/mvcad.mjs build <case> --background` detached (output of the launcher in `model/full/viewer_build_spawn.log`). 202 `{started, pid, command}`; 409 if a build is running (live pid); 501 if `mvcad.mjs` is missing. |
| `GET /api/events` | Server-Sent Events. `event: hello` then `event: change` with `data: {"paths": ["stages/stages.json", ...], "time"}` (case-relative, forward slashes, debounced 150 ms). |

Writes are queued in the server, so quick edits never lose each other. Requests whose `Host` is not
localhost, and writes from another site's `Origin`, are refused. File watching: one recursive
`fs.watch` on macOS and Windows, one watcher per folder on Linux (a recursive watch there loses files
replaced by rename), polling if watching fails, and a 2 s poll of the key files as a backstop.

## Adding a view (for agents)

Write `views/<id>.json` and give the human its link: `http://127.0.0.1:5180/#/view/<id>`. The viewer has no list
of views. A view with `layout: "slice"` opens the **slice overlay**: the stack slice with the model's cross-sections
drawn on it, beside the model clipped to a slab (Section slider or arrow keys move the slice; *Close slice* goes
back). The link of a page-only view (`views/<id>/index.html`) leads to the page:

```json
{
  "id": "spot_A",
  "title": "False junction at arteriole",
  "layout": "split",
  "left": { "source": "reference" },
  "right": { "source": "stage:03_crossfix" },
  "camera": { "target": [232, 28, 197], "position": [352, -17, 227], "up": [0, 0, 1], "height": 90 },
  "clip": { "axis": "x", "center": 232, "thickness": 30 },
  "highlight": { "segments": [17, 18], "points": [[232.6, 28.1, 197.5]] },
  "notes": "Segment **17** joins two vessels at different depths.\n\n- If both continue straight on, cut it."
}
```

`notes` take paragraphs, `- ` lists, `**bold**`, `` `code` `` and https links (no HTML).

## Adding a custom page (for agents)

Write `views/<id>/index.html` (and optionally `views/<id>.json` with a title and notes). It is served
from the same origin, so it can use the API and the viewer's modules without any build step:

```html
<link rel="stylesheet" href="/viewer/styles.css" />
<canvas id="c"></canvas>
<script type="module">
  import { getStages, loadJson, onCaseChange } from '/viewer/lib/case.js';
  import { parseCenterlines, buildLines, buildBody } from '/viewer/lib/centerlines.js';
  import { Viewport } from '/viewer/lib/viewport.js';
  // const cl = parseCenterlines(await loadJson('stages/02_final.json'));
  // const vp = new Viewport(document.body); vp.content.add(buildBody(cl).object); vp.fit(cl.box, 'iso');
  // onCaseChange((paths) => ...)  live reload
</script>
```

`tests/viewer/demo_page_diameters.html` is a complete example (a diameter histogram by label).

| Module | Exports |
| --- | --- |
| `lib/case.js` | `api`, `caseUrl(rel)`, `loadJson(rel)`, `loadBinary(rel)`, `getCase/putCase/getStages/getReferences/getViews/getBoard/getDiving/getFlags/postFlag/patchFlag/postEdit/undoEdit/getBuild/startBuild`, `onCaseChange(cb)`, `loadStack(rel)`, `virtualStack(domain, axis)`, `makeStackFrame(meta)` (pixel ⇄ model), `loadImage(url)`, `renderNotes(text, el)` |
| `lib/centerlines.js` | `parseCenterlines(json)`, `pickSegments(cl, segments)`, `buildLines(cl, opts)`, `buildBody(cl, opts)`, `segmentColorer`, `pickBody`, `pickNearestPoint`, `nearestOnCenterline`, `segmentsBox`, `segmentMidpoint`, `LABEL_COLORS`, `setLabelTheme(dark)` |
| `lib/diving.js` | `readDiving(json)`, `matchDiving(cl, vessels)` (which segments lie along the paths of the diving vessels), `fromTheTop(cl, segments, vessel)` |
| `lib/flag.js` | `drawFlag(ctx, x, y, size, color)`, `flagCursor(color)`, `flagIcon(color)` |
| `lib/slice.js` | `sliceSections(cl, axis, value)` (cross-section circles), `SliceView` (2D slice canvas with overlay, zoom, click), `SLICE_COLORS` |
| `lib/tags.js` | `Tags(viewport)` (name tags on lines in a view, clear of each other), `placeTags(tags, area)` |
| `lib/viewport.js` | `Viewport` (renderer, ortho camera z-up, orbit controls, clip slab, domain box, pins, `fit`, `view`, `flyTo`, `getCamera/setCamera`, `setTheme`, `setFaded`, `scaleBar`), `linkCameras(a, b)`, `mirrorCursor(a, b, enabled)` |

three.js r186 is vendored in `vendor/` (`three.module.min.js` is `build/three.module.js` bundled and
minified with esbuild; the addons are copied unchanged except their `from 'three'` import, which points
at `../../three.module.min.js` so no import map is needed). License: `vendor/LICENSE-three.txt` (MIT).
The typeface is IBM Plex Sans, vendored in `vendor/fonts/`. License: `vendor/LICENSE-ibm-plex.txt` (OFL 1.1).

## Tests

```
node --test tests/viewer/server.test.mjs           # API: case PUT validation, flags, traversal, views, events, build
node --test tests/viewer/diving.test.mjs           # diving vessels: which segments are theirs, where the names go
node --test tests/viewer/browser.test.mjs          # headless Chrome end to end, screenshots (needs playwright-core + Chrome)
MVCAD_DEMO_PROJECT=path/InVivo1.mvcad MVCAD_SCREENS=out/ MVCAD_PERF=1 node --test tests/viewer/browser.test.mjs
node tests/viewer/make_demo_case.mjs <project.mvcad> <case>   # demo case: stages, synthetic reference + stack, views, a flag
node tests/viewer/make_large_case.mjs <case>                  # 15k segments / 1M points
```
