# SSp1 pipeline (hand-over copy, 17 Dec 2026)

Scripts only: no image data, volumes or meshes. Copied from the lab PC (Windows, Python 3.11.9, Node 24.16, Zig 0.14.1).

- `SSp1_README.md`: what was done on SSp1, frame, order of scripts, current stage, open questions.
- `ssp1_scripts/`: SSp1 scripts (from `D:\Mithun_Files\KimLab_SSp_network\scripts`). They find their data as `../raw` and
  `../work` next to the scripts folder, so keep that layout. `ssp1_edits/`: review edit lists (only `empty.json` so far).
- `bg1-2/`: the BG1-2 pipeline from `D:\Mithun_Files\Hernandez_Fig1_network`: `cleanup_scripts` (image to first graph),
  `cfd_model_scripts` (s0-s9, edits, view, s4_geometry, s4b_exits ...), `cfd_model_edits*` (hand-made edit lists),
  `REVIEW_BRIEF.md`, `v2/` (measure, diam, geom, export, smooth, bends, loops2, make_mvcad, check, spread, flow, post,
  compare, example), `HOW_TO_BUILD_GEOMETRY.md` (the build guide) and `BG1-2_v2_geometry_README.md`.
  Paths inside them are Windows paths on the lab PC; see the guide's "Using the scripts on another network".
- `requirements_labpc.txt`: pip freeze of the lab PC Python. The ones used: numpy, scipy, numba, scikit-image,
  networkx, tifffile, pandas, matplotlib.
- Mesh engine: `scripts/network.mjs` in this repo (Node 24) compiles `engine/network.cpp` with `zig c++ -O3 -march=native`
  on first use (Zig from `.tools/zig-*` or the ZIG variable; on Linux the kernel is `.tools/network`). It uses all cores.
