# MVCAD agent kit: instructions for coding agents

Read this file first. It is written for any coding agent (Claude Code, Codex, Cursor, Gemini CLI, Copilot,
Aider, ...) and for the person working with it. Nothing here depends on a particular agent.

## What MVCAD is

MVCAD builds CFD-ready geometry of microvessel networks from in vivo image stacks (TIFF). **You, the agent,
build the geometry; the human reviews it.** The work goes in stages: image stack -> vessel mask -> centerlines
-> vessel graph with one diameter per segment -> `.mvcad` project -> closed, rounded wall mesh for the
solver. After each stage you write the result into a *case folder*. A local viewer shows the human the in vivo
reference on the left and your model on the right, lets them flag points and leave notes, and you read
those and fix the model. At the end the full-fidelity mesh is built in the background, ready for the
solver and for Tecplot.

What is in this folder:

| Path | What |
| --- | --- |
| `mvcad.mjs` | The command line: `node mvcad.mjs help`. Needs only Node 22 or newer. |
| `lib/` | JavaScript behind the CLI: `.mvcad` read/write, kernel input, case checks, the full build. |
| `engine/network.cpp`, `engine/bin/` | The surface kernel and prebuilt binaries for Windows, Linux and macOS. |
| `viewer/` | The review viewer: `viewer/server.mjs` and a static page, no build step (see `viewer/README.md`). |
| `pipeline/` | Python steps from image stack to `.mvcad`. Each step's usage is in its docstring. |
| `tools/mvcad_case.py` | Python helpers to write case files (stages, references, views, flags). |
| `tools/stack_setup.py` | Reads the TIFFs and sets up the frame, the box and step 01. |
| `tools/slice_review.py` | Draws every vessel over its raw slices; you decide keep, correct or remove for each. |
| `tools/mvcad_file.py` | Read and write compact `.mvcad` projects as numpy columns. |
| `tools/review.py` | Doubtful spots of a large network per region, with close-ups; see `docs/REVIEW_BY_REGION.md`. |
| `tools/spots.py` | Meshes single places of a finished project at the final size, to see in seconds whether the wall is good there. |
| `docs/HOW_TO_BUILD_GEOMETRY.md` | **The build guide.** Read it before building a geometry. |
| `docs/CASE_FORMAT.md` | The case folder contract: every file, every field. |
| `examples/` | A small synthetic case and the recipe for Armaan's in vivo network. |
| `SourceFiles/` | Where the human puts the TIFF files, one folder per stack. Only read them. Gitignored. |
| `STARTING_PROMPT.md` | The prompt the human copies to start a case with you. |
| `cases/` | Where cases live by default. Not part of the kit's history (gitignored). |

## Pick up here

Do this at the start of every session, also when someone else (or another agent) worked on the case before you:

```bash
pip install -r requirements.txt              # once: numpy, scipy, scikit-image, tifffile, networkx, pillow
ls cases/                                    # which cases exist
node mvcad.mjs status cases/MyNet            # where this case stands, and the next step to take
node mvcad.mjs flags cases/MyNet             # what the human flagged and nobody answered yet
```

`status` reads the case folder, which holds everything: there is no other state, so you never need the earlier
conversation. Its "Next" list names the command to run. Start the viewer for the human early and tell them the
address (`node mvcad.mjs serve cases/MyNet`, http://127.0.0.1:5180). It keeps running, so use a second terminal or a
background process; it opens the browser unless you pass `--no-open`.

| The job | Command | Where it is explained |
| --- | --- | --- |
| New case | `node mvcad.mjs init cases/MyNet` | step 1 below |
| TIFF reference | `python tools/stack_setup.py TIFFS --case cases/MyNet`, then step 01 | step 2; guide, [Set up the TIFF reference](docs/HOW_TO_BUILD_GEOMETRY.md#set-up-the-tiff-reference) |
| Build the network | `python pipeline/run.py cases/MyNet --from 02 --audit-rounds 3` | guide, [Build steps](docs/HOW_TO_BUILD_GEOMETRY.md#build-steps) |
| Check every vessel on its raw slices | `python tools/slice_review.py cases/MyNet` | step 3; guide, [Check every vessel on its raw slices](docs/HOW_TO_BUILD_GEOMETRY.md#check-every-vessel-on-its-raw-slices) |
| Read and answer flags | `node mvcad.mjs flags cases/MyNet` | steps 4-5; guide, [Resolving flags](docs/HOW_TO_BUILD_GEOMETRY.md#resolving-flags) |
| Final model | `check`, `build --background`, `verify` | step 6; guide, [Checks and limits](docs/HOW_TO_BUILD_GEOMETRY.md#checks-and-limits) |

To try the whole chain first, run `python examples/synthetic/run_synthetic.py` (about a minute).

**Keep the message board current.** The viewer has a small board for you, below Section view. Use it to tell the human what
you are doing now, in one or two short plain sentences (at most 200 characters):

```bash
node mvcad.mjs say cases/MyNet "Rebuilding from step 03 after your removal of segment 48. About 8 minutes."
```

Write it when you start on something, when you turn to something else, before every long run (with the time you expect),
and when you stop: say then what you wait for ("Waiting for your review of the two flags I answered."). Each text replaces
the last one. No history, no file names, no numbers that do not matter to the human. Never leave a text that is no longer
true.

## The way of working

1. **Ask for the inputs and make the case.** You need the image stack, the pixel size, the slice spacing and which
   channel holds the vessels. The images are usually in a folder in `SourceFiles/`; when the human names no folder, look
   there, and ask if there is more than one. Ask the human for anything the files do not say. `node mvcad.mjs init cases/<name>`.
2. **Set up the TIFF reference.** `python tools/stack_setup.py PATH` prints what the files say (slices, channels, pixel
   size, mask or raw). With `--case cases/<name>` it writes the frame and a first box into `case.json` and prints the
   step 01 command, which makes the left panel: the slices, and a 3D surface of the vessels. Look at both before you go
   on: a wrong channel, pixel size or slice order spoils everything after it. The human sets Lx, L\*, Nx, Ny, Nz and
   the Lagrangian mesh size in the **Domain** panel; until they do, say that the box is your proposal.
3. **Build stage by stage** (steps 02 to 12). Every step writes `stages/<id>.json` and its entry in
   `stages/stages.json`; the viewer refreshes by itself. If you write a step of your own, do the same (status
   `running`, then `done` or `failed`, with `stats` and short `notes`). Make a view in `views/<id>.json` for each spot
   the human should judge (suspected crossings, + junctions, blobs, large diameter jumps, dead ends, vessels near the
   faces): a camera, a clip slab or a slice index, highlighted segments, and `notes` that say what to look for. The
   viewer has no list of views, so give the human the links (`http://127.0.0.1:5180/#/view/<id>`), the few that matter
   most first. Then ask them to press **Flags** and click on anything that looks wrong.

   **Before you show a stage to the human, check every vessel on its raw slices yourself.** The mask and the audits
   cannot see a vessel that the mask made up. `python tools/slice_review.py cases/<name>` draws each vessel over the
   source slices at its own depth, with side views, the doubtful ones first. Look at every picture and decide each
   vessel: `--decide ID keep|correct|remove "what the slices show"`. Remove what has no lumen of its own (wall bumps,
   specks, stubs to a face), correct what is real but wrong, rebuild, and look again until every vessel is decided.
   The human should find what you could not tell from the image, not what one look at a slice would have shown.
4. **Read the flags.** The human's flags are in `review/flags.json`, and nowhere else. `node mvcad.mjs flags
   cases/<name>` prints the open ones with their number, the point, the segment and its diameter, the nearest junction,
   the slice and the note, and shows the human that you have seen them. A flag without a note means "check this place".
   Every flag has a number; `#12` in a note or a reply refers to flag 12 (the listing shows what #12 says, and the viewer
   links it). Use the numbers yourself: "Same cause as #3." Commands take the number (`12`) or the id. `--wait` returns as soon as there is an open flag, `--json`
   gives everything. Look again before every rebuild and before the full build.
5. **Resolve each flag.** Say that you start on it (`flags cases/<name> --working ID`): the human sees Seen, Working,
   Needs you and Resolved on every flag. Compare the place with the image. Fix the cause in the pipeline (an edit file in
   `edits/`, a label, a parameter), never by patching an output by hand; a flag's position is in the model frame and can
   go straight into an edit file. Rebuild from the step it affects, look at the result there, then close it one of two
   ways:

   - **Resolve it yourself** when the fix was simple and straightforward, the image leaves no doubt, and you looked at
     the result: say what you changed and where. The human can reopen it.
   - **Send it to the human** ("Needs you") only when you need them: a question, a choice between two readings of the
     image, or a change they should judge before you go on. Say exactly what you need. It stays open in their
     *Needs you* list until they reply (it comes back to you) or resolve it.

   ```bash
   node mvcad.mjs flags cases/<name> --resolve 7 "Cut the bridge in edits/25_review.json; the trunk now passes over."
   node mvcad.mjs flags cases/<name> --reply 8 "Slices 12 to 15 show the lumens joining, so I kept the junction. Cut it like #7?"
   ```

   A flag marked EDIT is a change the human made in the viewer's **Edits** section: a new diameter, or a vessel removed. It
   is already saved in `edits/`; keep it, rebuild from the step the flag names, and change the vessels around it when they
   need it (guide, [Resolving flags](docs/HOW_TO_BUILD_GEOMETRY.md#resolving-flags)). Answer it like any other flag.

   Answer every flag, one by one; the answer shows in the viewer. When in doubt, it needs the human: never resolve a flag
   whose fix you have not looked at, or one where you kept the model as it was against what the human asked. Resolve an
   EDIT flag only when the vessels around it needed nothing, or only a clear change. Repeat 3 to 5 until no flag is open
   or waits for the human, and they say the geometry is right.
6. **Final model.** Step 12 writes `model/<name>.mvcad` and sets `model` in `case.json`. Then:

   ```bash
   node mvcad.mjs check cases/<name>                 # are the case files right?
   node mvcad.mjs build cases/<name> --background    # or the human presses Build full model
   node mvcad.mjs status cases/<name>                # until the full build is done (model/full/build_status.json)
   node mvcad.mjs verify cases/<name>                # is the mesh right? writes model/full/verify.json
   ```

   Every FAIL means: change the model and rebuild. Every LOOK needs a look and a sentence in your report. Report the
   numbers, the assumptions (pixel size, spacing, labels) and what was not checked.

## The case folder

The full contract is [docs/CASE_FORMAT.md](docs/CASE_FORMAT.md). In short (all lengths µm, model frame):

```
cases/<name>/
  case.json                  name, domain, Lstar_um, grid, mesh.size_um, frame, model
  reference/references.json  left panel items: surfaces (.stl/.glb), stack/stack.json + slice PNGs
  stages/stages.json         ordered stages: id, title, kind, file, status, updated, notes, stats
  stages/<id>.json           centerlines: flat points + segments {id, p, d|dp, label, flag}
  views/<id>.json            your review views; views/<id>/index.html for custom pages
  review/flags.json          the human's flags and edits, numbered; you reply, resolve or ask
  review/board.json          your message board in the viewer (node mvcad.mjs say)
  review/slice_review.json   your keep / correct / remove for each vessel, from tools/slice_review.py
  edits/                     your corrections and the human's edits, applied by the pipeline on every rebuild
  work/                      the pipeline's own files
  model/<name>.mvcad         the project the full build uses
  model/full/                full build outputs + build_status.json + build.log + verify.json
```

Rules that trip agents up:

- `case.json` `domain`, `Lstar_um`, `grid`, `mesh.size_um` and `output_dir` belong to the human once they set them in the
  viewer. Read them; do not overwrite them.
- **The case.json domain wins** over the project's own box. `build` refuses to run if the `.mvcad` was made for
  another box, because the vessel ends must lie on the domain faces. Rebuild the `.mvcad` for the domain.
- `domain.min` is `[0, 0, 0]`: put the model frame's origin at the domain corner.
- Stage files can hold a million points. Write compact JSON with rounded coordinates.
- Never drop fields you do not know from a case file; other tools write them.

## Commands

```
node mvcad.mjs init <case> [--name N] [--model FILE.mvcad]
node mvcad.mjs serve <case> [--port 5180] [--no-open]
node mvcad.mjs status <case> [--json]
node mvcad.mjs flags <case> [--all] [--json] [--wait [--timeout SEC]]
node mvcad.mjs flags <case> --working ID              ID: the flag number (12) or its id
node mvcad.mjs flags <case> --resolve ID "text"        simple fix, done: resolved
node mvcad.mjs flags <case> --reply ID "text" [--status needs_you|open|resolved]   needs the human (default)
node mvcad.mjs say <case> "what you are doing now"
node mvcad.mjs check <case> [--json]
node mvcad.mjs build <case> [--background] [--size UM] [--threads N] [--out DIR]
node mvcad.mjs verify <case> [--json]
node mvcad.mjs info <file.mvcad>
node mvcad.mjs network info PROJECT.mvcad
node mvcad.mjs network build PROJECT.mvcad OUT [--size 0.4] [--inp] [--dat] [--surf] [--spots] [--threads N]
node mvcad.mjs network convert PROJECT.mvcad OUT.mvcad [--json]
node mvcad.mjs network compile [--native | --all]
node mvcad.mjs network kernel
```

- A bare case name means `cases/<name>`; anything with a slash is a folder path. Quote paths with spaces.
- `build` writes, into `<case>/model/full/` (or the human's `output_dir` in `case.json`, or `--out DIR`): `<name>_Mesh` (solver wall mesh, Abaqus-style, µm),
  `MyGeom.dat` (Tecplot, µm), `MyGeom_nondim.dat` (coordinates / L\*, only when `Lstar_um` is set),
  `<name>.surf`, `<name>_openings.csv`, `build.log` and `build_status.json`. `--size` overrides
  `mesh.size_um` for a quick look (`--size 1.1` gives a light mesh in seconds).
- `network build` is the plain kernel run on any project; its last output line is a JSON summary. Use it for
  intermediate checks, e.g. `--size 1.1 --dat` for a light Tecplot copy.
- `info` prints a project summary: points, curves, box, joints, openings, diameter range.
- `check` looks at the case files, `verify` at the finished mesh. Both exit with code 1 when something is wrong.

### The network kernel

`engine/bin/` holds prebuilt kernels for `win-x64`, `linux-x64`, `macos-arm64` and `macos-x64`, built from
`engine/network.cpp` with Zig 0.14 for a portable CPU baseline and without fused multiply-add, so every
computer gives the same mesh. `node mvcad.mjs network kernel` shows which one runs. If none fits, or if
`engine/network.cpp` was changed (its hash is in `engine/bin/manifest.json`), the CLI compiles the kernel into
`.tools/` with Zig: `pip install "ziglang==0.14.*"`, or set `ZIG` to a zig executable. `MVCAD_KERNEL` forces a
kernel binary. After changing `engine/network.cpp`, rebuild all prebuilt kernels with
`node mvcad.mjs network compile --all`.

How the kernel reads a project (from the build guide):

- A curve is a vessel, and a point shared by two curves is a junction.
- The diameter on a node belongs to the span that ends at that node. The first node has none.
- An end is open only if it lies exactly on a box face, within 0.000001 µm.
- A point named `Opening 12` becomes opening 12. Others are numbered in curve order.
- Rounding is given as a diameter at the junction, so 6 means a 3 µm radius.

## Lab rules

These apply to every network unless Mithun says otherwise. They come from the build guide.

1. A vessel keeps one constant diameter between junctions. Diameter changes only at a split or a merge, with a smooth transition.
2. Flow runs A5 to A1, then capillary, then V1 to V5: arterial inflow, splits at bifurcations down to the capillaries, then merge after merge into the venules. A path that splits, merges and splits again is a hint to check the image there, not a proof of a false connection: 6 to 11% of the capillaries in published networks do it. Two vessels that crossed over each other may have been joined by mistake, so compare such places with the image (see Crossings in [the build guide](docs/HOW_TO_BUILD_GEOMETRY.md)).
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

And for agents in particular:

- When a check fails, change the model (the vessel graph or the `.mvcad`) and rebuild everything after it.
  Never patch the mesh, a deck or a branch file alone.
- Write down every assumption (pixel size, slice spacing, artery and vein labels) in the stage `notes` and in
  your report. Say what you did not check.
- Keep the human's data where it is. Work in the case folder; do not write into the image folder.
- No absolute personal paths in anything you write into the kit; case files use relative paths.

## Where to go next

- **[docs/HOW_TO_BUILD_GEOMETRY.md](docs/HOW_TO_BUILD_GEOMETRY.md)**: the build steps, the checks and their
  limits, the reference geometries, the mistakes made before. Read it before you start.
- **`pipeline/`**: the Python steps. Run them from the kit folder as modules
  (`python -m pipeline.steps.<step> <case> ...`); each prints its usage with `--help`.
- **`examples/`**: a case to try the loop on in a few minutes.
- **[docs/CASE_FORMAT.md](docs/CASE_FORMAT.md)** and `viewer/README.md`: the file contract and the viewer API.
- Tests: `node --test "tests/**/*.test.mjs"` (CLI, project files, viewer) and the Python tests under
  `tests/pipeline/`.
