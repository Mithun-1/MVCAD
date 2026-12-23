# MVCAD agent kit: instructions for coding agents

Read this file first. It is written for any coding agent (Claude Code, Codex, Cursor, Gemini CLI, Copilot,
Aider, ...) and for the person working with it. Nothing here depends on a particular agent.

## What MVCAD is

MVCAD builds CFD-ready geometry of microvessel networks from in vivo image stacks (TIFF). **You, the agent,
build the geometry; the human reviews it.** The work goes in stages: image stack -> vessel mask -> centerlines
-> vessel graph with one diameter per segment -> `.mvcad` project -> closed, rounded wall mesh for the
solver. After each stage you write the result into a *case folder*. A local viewer shows the human the in vivo
reference on the left and your model on the right, lets them probe points and leave comments, and you read
those comments and fix the model. At the end the full-fidelity mesh is built in the background, ready for the
solver and for Tecplot.

What is in this folder:

| Path | What |
| --- | --- |
| `mvcad.mjs` | The command line: `node mvcad.mjs help`. Needs only Node 22 or newer. |
| `lib/` | JavaScript behind the CLI: `.mvcad` read/write, kernel input, case checks, the full build. |
| `engine/network.cpp`, `engine/bin/` | The surface kernel and prebuilt binaries for Windows, Linux and macOS. |
| `viewer/` | The review viewer: `viewer/server.mjs` and a static page, no build step (see `viewer/README.md`). |
| `pipeline/` | Python steps from image stack to `.mvcad`. Each step's usage is in its docstring. |
| `tools/mvcad_case.py` | Python helpers to write case files (stages, references, views) and to read and answer comments. |
| `tools/mvcad_file.py` | Read and write compact `.mvcad` projects as numpy columns. |
| `docs/HOW_TO_BUILD_GEOMETRY.md` | **The build guide.** Read it before building a geometry. |
| `docs/CASE_FORMAT.md` | The case folder contract: every file, every field. |
| `examples/` | A small synthetic case and the recipe for Armaan's in vivo network. |
| `cases/` | Where cases live by default. Not part of the kit's history (gitignored). |

## Quick start

```bash
pip install -r requirements.txt              # once: numpy, scipy, scikit-image, tifffile, networkx, pillow
node mvcad.mjs init cases/MyNet              # case folder skeleton + case.json
node mvcad.mjs serve cases/MyNet             # viewer at http://127.0.0.1:5180 (leave it running)
# ... run the pipeline steps, writing stages into cases/MyNet (see docs/HOW_TO_BUILD_GEOMETRY.md) ...
node mvcad.mjs check cases/MyNet             # validate the case files
node mvcad.mjs build cases/MyNet --background   # full-fidelity mesh into cases/MyNet/model/full
```

Start the viewer for the human early, and tell them the address. Run `serve` in a separate terminal or as a
background process, because it keeps running; it opens the browser unless you pass `--no-open`.

## The review loop

1. **Ask for the inputs.** Find the image stack, the pixel size and slice spacing, and which channel holds the
   vessels. Ask the human for anything you cannot read from the files; write down what was assumed.
2. **Make the case.** `node mvcad.mjs init cases/<name>`. Put the image-to-model frame in `case.json`
   (`frame.image_to_model`). Ask the human to set the **computational domain and L\*** (and the solver grid
   and mesh size) on the viewer's input page. Until they do, propose a domain in `case.json` and say so.
3. **Build stage by stage.** For every pipeline stage write `stages/<id>.json` and its entry in
   `stages/stages.json` (status `running`, then `done` or `failed`, with `stats` and short `notes`). Put the in
   vivo references in `reference/` (a light marching-cubes surface of the mask, the stack slices as PNG).
   The viewer refreshes by itself when files change.
4. **Make review views.** The viewer has base views. Add your own in `views/<id>.json` for anything the human
   should look at: suspected crossings, + junctions, blobs, large diameter jumps, dead ends, vessels near the
   faces. One view per spot, with a camera, a clip slab or a slice index, and highlighted segments. Explain
   in `notes` what you want them to judge. Custom pages go in `views/<id>/index.html`. The viewer has no list of
   views: give the human the links (`http://127.0.0.1:5180/#/view/<id>`), the few that matter most first.
5. **Read the review.** The human plants flags with notes in the viewer. Read `review/comments.json` and work on every comment with `status: "open"`.
   Each has a model-frame `position`, the `stage`, `view` and often the `segment` it was made on.
   Fix the cause in the pipeline (an edit file, a changed parameter), never by patching an output by hand.
   Rebuild the affected stages.
6. **Answer.** Add a reply to each comment (`{"author": "agent", "created": ISO time, "text": ...}`) saying what
   you changed and where, and set `status` to `addressed`, or to `wontfix` with the reason. Only the human
   sets `resolved`. Keep every field you did not change; write the file atomically. With Python:
   `python tools/mvcad_case.py comments cases/<name>` and `python tools/mvcad_case.py reply cases/<name> <id> "text"`.
7. **Repeat 3-6** until the human has no open comments and says the geometry is right.
8. **Full-fidelity build.** Write the final `.mvcad` to `model/<name>.mvcad`, set `model` in `case.json`, run
   `node mvcad.mjs check`, then `node mvcad.mjs build cases/<name> --background` (or the human presses
   *Build full model* in the viewer). Follow `model/full/build_status.json` until `state` is `done` or
   `failed`. Then run the checks of the build guide on the result and report them.

## The case folder

The full contract is [docs/CASE_FORMAT.md](docs/CASE_FORMAT.md). In short (all lengths µm, model frame):

```
cases/<name>/
  case.json                  name, domain, Lstar_um, grid, mesh.size_um, frame, model
  reference/references.json  left panel items: surfaces (.stl/.glb), stack/stack.json + slice PNGs
  stages/stages.json         ordered stages: id, title, kind, file, status, updated, notes, stats
  stages/<id>.json           centerlines: flat points + segments {id, p, d|dp, label, flag}
  views/<id>.json            your review views; views/<id>/index.html for custom pages
  review/comments.json       the human's comments; you reply and set status
  model/<name>.mvcad         the project the full build uses
  model/full/                full build outputs + build_status.json + build.log
```

Rules that trip agents up:

- `case.json` `domain`, `Lstar_um`, `grid`, `mesh.size_um` and `output_dir` belong to the human once they set them on the
  input page. Read them; do not overwrite them.
- **The case.json domain wins** over the project's own box. `build` refuses to run if the `.mvcad` was made for
  another box, because the vessel ends must lie on the domain faces. Rebuild the `.mvcad` for the domain.
- `domain.min` is `[0, 0, 0]`: put the model frame's origin at the domain corner.
- Stage files can hold a million points. Write compact JSON with rounded coordinates.
- Never drop fields you do not know from a case file; other tools write them.

## Commands

```
node mvcad.mjs init <case> [--name N] [--model FILE.mvcad]
node mvcad.mjs serve <case> [--port 5180] [--no-open]
node mvcad.mjs check <case> [--json]
node mvcad.mjs build <case> [--background] [--size UM] [--threads N] [--out DIR]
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
- `check` exits with code 1 when there are errors; read its messages and fix the files.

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
2. Flow runs A5 to A1, then capillary, then V1 to V5: arterial inflow, splits at bifurcations down to the capillaries, then merge after merge into the venules. A path that splits, merges and splits again is usually a sign that two vessels crossing over each other were joined by mistake. Check every such place against the image (see Crossings in [the build guide](docs/HOW_TO_BUILD_GEOMETRY.md)).
3. Question large diameter changes. They can be image artifacts, so a raw-stack reading is a reference and not the truth.
4. Junctions are rounded by the geometry engine, nominally to a 3 µm radius.
5. Every boundary vessel ends flush with a box face. The box may extend about 10 µm past the image to allow this.
6. Every opening has its own pressure patch with clear room around it. A small vessel may be moved, or sent to another face, to get that room.
7. The shortest side of the box is y, and the model is built in that frame from the start.
8. Maximum mesh size is 0.4056 µm, the lab's gmsh setting. 30 million triangles is not too many.
9. Do not test or size anything against the current red cell banks. New mouse cells are coming.
10. Mesh names follow `BG1-2_Mesh` for the wall and `BG1-2_CentMesh` for the centerlines, without a file ending.
11. Two branches that leave a vessel at almost the same point (a + junction), and a large non-round blob where several vessels meet, are almost always vessels passing over or under each other, usually an image artifact. Do not connect them there. If one of the two branches is a short vessel that only runs to a face, leave it out.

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
