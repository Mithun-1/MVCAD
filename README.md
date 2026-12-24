# MVCAD agent kit

MVCAD turns an in vivo image stack of a microvessel network into a CFD-ready wall mesh. Your coding agent
does the building; you review each stage in a viewer in your browser, plant a flag on anything that
looks wrong, and the agent fixes it. At the end the full mesh is built for the solver, with Tecplot files
to look at.

It works with any coding agent that can run commands in a folder: Claude Code, Codex, Cursor, Gemini CLI,
GitHub Copilot and others. Everything runs on your own computer, offline.

### [⬇ Download MVCAD-agent-kit.zip](https://github.com/Mithun-1/MVCAD/releases/latest/download/MVCAD-agent-kit.zip)

The zip is the latest release, with the mesh kernel prebuilt for Windows, macOS and Linux. Older versions are on the
[releases page](https://github.com/Mithun-1/MVCAD/releases).

![The MVCAD review viewer showing the Hernandez Fig. 1 cortex network, arterioles red, venules blue, capillaries grey](docs/images/viewer.jpg)

## Models built with MVCAD

**Mouse cortex, Hernandez Fig. 1** (the lab's BG1-2 geometry). A 580 × 377 × 580 µm block from a 2-photon stack:
1,994 vessel segments, 242 openings on all six faces, and a wall mesh of 26.7 million triangles at a mean side of
0.389 µm.

<p>
  <img src="docs/images/bg1-2_mesh.jpg" alt="BG1-2 wall mesh in its 580 by 377 by 580 µm box" width="49%" />
  <img src="docs/images/bg1-2_junctions.jpg" alt="Close-ups of three BG1-2 junctions at two mesh sizes" width="49%" />
</p>

*Left: the whole network in its box. Right: three junctions, rounded by the engine, at a coarse mesh (top) and at the lab's
0.4056 µm mesh size (bottom).*

**Somatosensory cortex, 1 mm³** (SSp1), from the Kim lab's FITC-filled whole-brain sample (Wu et al., *Cell Reports*
2022). 14,634 segments with 1,443 openings, and a mesh of 141 million triangles in one connected piece.

![SSp1: maximum projection of the image next to the vessel graph traced from it](docs/images/ssp1_image_and_graph.jpg)

*Left: the image, maximum projection from the top. Right: the vessel graph traced from it, coloured by depth.*

**Whole mouse brain, large vessels**, from the same Kim lab sample: 1,123 vessels in a 10.6 × 6.6 × 12.3 mm box,
meshed at 8 µm for 3D printing.

<img src="docs/images/whole_brain_big_vessels.jpg" alt="Large vessels of the whole mouse brain, oblique view" width="60%" />

## What you need

- **Node.js 22 or newer**: https://nodejs.org (the LTS installer is fine). Check with `node --version`.
- **Python 3.10 or newer** with a few packages. In the kit folder run:

  ```
  pip install -r requirements.txt
  ```

- A coding agent.

Nothing else: no `npm install`, no compiler. The mesh kernel comes prebuilt for Windows, macOS (Intel and
Apple silicon) and Linux.

## Getting started

1. [Download the zip](https://github.com/Mithun-1/MVCAD/releases/latest/download/MVCAD-agent-kit.zip) and unzip it
   somewhere convenient. Paths with spaces are fine.
2. Open your agent in the unzipped folder (the one with `AGENTS.md` in it).
3. Put your TIFF files in a folder inside `SourceFiles/`, for example `SourceFiles/Mouse3_Cortex/`.
4. Copy the prompt from **[STARTING_PROMPT.md](STARTING_PROMPT.md)**, fill in the folder, the pixel size and the slice
   spacing, and send it to your agent.
5. The agent starts the viewer. Open **http://127.0.0.1:5180** in your browser if it does not open by itself.
   - In the **Domain** panel, set Lx, L\*, the solver grid (Nx, Ny, Nz) and the mesh size.
   - The **left panel** shows the in vivo reference (a surface from your stack, the slices); the **right
     panel** shows the model, stage by stage, from the centerlines to the final body.
   - Press **Flags** and click on the model to plant a flag with a note for the agent. Use the section views and the slice slider
     to compare the model with the image. The agent may add extra views of places it wants you to check.
6. Tell the agent when you have planted flags. It reads them and fixes the model. It resolves a flag itself when the
   fix is simple and clear, and puts the rest in your *Needs you* list with a question or something to judge. Flags are
   numbered, so a note can say "same as #3". Repeat until you are happy.
7. Ask for the full build (or press **Build full model** in the viewer). The results are in
   `cases/<name>/model/full/`: `<name>_Mesh` for the solver, `MyGeom.dat` (µm) and `MyGeom_nondim.dat`
   (divided by L\*) for Tecplot. The agent then checks the mesh (`verify.json` in the same folder) and reports.

To go on with a case later, or with another agent, open it in the kit folder and say: *Read AGENTS.md and pick up
`cases/<name>`.* Everything is in the case folder, so nothing depends on the earlier conversation. Your flags are in
`cases/<name>/review/flags.json`.

Your cases are kept in `cases/`. To start the viewer yourself on a case:

```
node mvcad.mjs serve cases/<name>
```

`node mvcad.mjs help` lists all commands.

## Good to know

- The viewer only listens on your own computer (127.0.0.1); nothing is uploaded anywhere.
- The viewer's 3D body is a fast preview for catching blobs, wrong junctions and wrong connections. The full
  build is exact.
- macOS may block the prebuilt kernel the first time because it was downloaded. MVCAD clears the quarantine
  flag of its own kernel; if it still refuses, run `xattr -dr com.apple.quarantine .` in the kit folder.
- If no prebuilt kernel fits your computer, MVCAD compiles one. That needs Zig: `pip install "ziglang==0.14.*"`.
- The build guide the agent follows is `docs/HOW_TO_BUILD_GEOMETRY.md`. It is worth reading too.

## For maintainers

- `node --test "tests/**/*.test.mjs"` runs the JavaScript tests.
- `node mvcad.mjs network compile --all` rebuilds the kernels in `engine/bin/` (needs Zig 0.14).
- `node scripts/package.mjs OUT.zip` writes a clean copy of the kit as a zip.
- **To publish a new download:** set `version` in `package.json`, merge, then push the matching tag, for example
  `git tag v0.5.0 && git push origin v0.5.0`. The workflow (`.github/workflows/kit.yml`) builds the kernels, runs the
  tests on Windows, macOS and Linux, and attaches `MVCAD-agent-kit.zip` to a release marked latest, so the download
  link above always gets the newest kit. The release zip is built from the repository alone, so files that are
  gitignored (lab data such as `examples/armaan_invivo/InVivo1.mvcad`) are not in it.
- The pictures above are in `docs/images/`. Keep pictures of unpublished lab data out of this public repository.
- The interactive CAD app that MVCAD used to be is kept on the branch `archive/cad-ui-2026-12`.
