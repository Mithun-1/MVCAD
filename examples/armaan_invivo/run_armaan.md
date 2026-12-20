# Armaan's in vivo network (InVivo1)

The recipe to rebuild InVivo1 with the kit on the lab PC, where Armaan's TIFFs are. The images are not in the kit.

## What is here

| File | What it is |
| --- | --- |
| `case.json` | The case settings: frame, box 420 × 70 × 520 µm, mesh 0.385 µm, solver grid 1050 × 175 × 1300 cells of 0.400 µm (NY = 176 in the solver's node count, NY − 1 = Ly / dx). L* is not set: set it on the viewer's input page |
| `edits/20_crossings.json` ... `24_round4.json` | The review edits of the delivered build (17 Dec 2026): 48 crossings, 52 + junctions and blobs, 3 short branches to a face. Volume frame (bare lists), 103 edits |
| `edits/labels.json` | The arteriole and venule calls, as points (our own call; no figure marks them) |
| `InVivo1.mvcad` | The delivered model, shown as stage `00_delivered` for comparison |
| `run_armaan.py` | Makes the case and runs every step |
| `make_proxy_stack.py` | Draws a stand-in stack from `InVivo1.mvcad`, to try the case without the TIFFs |

## Source and frame

- 36 segmented slices `Z1407_ch02` to `Z1442_ch02` (on the lab PC the copy is named `Article 3D Model Replication Processed-20000..20035.tif`; any `*.tif` in name order works), 8-bit, 400 × 500 px, 11 grey levels: Armaan's masks, not raw
  intensity, so the pipeline runs in mask mode.
- Pixel size 1 µm (Armaan). Slice spacing 1.5 µm: our own choice, inferred from vessel shape (vessels in the image
  plane are about 1.5 times wider than they are thick with 1 µm slices). If the microscope's z-step turns up,
  change `image_to_model` in `case.json` and rebuild from step 01.
- Model frame: x = column + 10.5, y = slice × 1.5 + 9, z = 509.5 − row. A rotation, not a mirror image.
- Image voxels fill x 10.5 to 409.5, y 9 to 61, z 10.5 to 509.5; the rest of the box is extrapolated vessel.

## Run it on the lab PC

From the kit folder (Windows: `py` or `python`; quote the path, it has spaces):

```bat
pip install -r requirements.txt
python examples\armaan_invivo\run_armaan.py "D:\...\InVivo_SourceImages\Armaan_PSA Tif File\Image Files 2_New"
node mvcad.mjs serve cases\InVivo1
```

That makes `cases\InVivo1`, copies the edits and labels, imports the delivered model as stage `00_delivered`, runs
steps 01 to 12 with two audit rounds (new audit edits become `edits\25_audit_r1.json` and so on), and builds a
coarse 1.1 µm mesh for the viewer. Options: `--case DIR`, `--no-edits` (start from the raw graph and let the audit
find the crossings again), `--audit-rounds N`, `--coarse 0` (no mesh), `--fresh` (delete the case first),
`--import-only` (only the case and the delivered model). A second run keeps the case, its edits and comments.

When the review is done: `node mvcad.mjs build cases\InVivo1 --background` writes the full mesh and Tecplot file
into `cases\InVivo1\model\full\`.

## What to compare with the delivered model

| | Delivered (17 Dec 2026) |
| --- | --- |
| Segments / curves / junctions | 485 / 225 / 261 |
| Openings | 186: Xmin 26, Xmax 24, Ymin 54, Ymax 51, Zmin 19, Zmax 12 |
| Length | 29.3 mm |
| Diameter | 3.2 to 14.1 µm, capillaries median 5.2 µm |
| Euler number | −262 (V 447, E 485, b 186) |
| Tightest bend ratio | 1.35 |
| Dead ends removed | 23 stubs, 1.1 mm |

Expect differences: the kit's skeleton and graph steps are the same algorithms but the edits are matched by
position, so an edit whose junction moved by more than its tolerance is logged as not applied (stage `03_graph`
`failed_edits`), and the audit proposes new ones. Look at every failed edit and every new proposal in the viewer.

## Trying it without the TIFFs

```bash
python examples/armaan_invivo/make_proxy_stack.py "cases/Armaan stand-in tiffs"
python examples/armaan_invivo/run_armaan.py "cases/Armaan stand-in tiffs" --case "cases/InVivo1 stand-in"
```

The stand-in is 36 slices of round tubes drawn from the delivered model (one diameter per segment, soft edge,
11 grey levels), so it has none of the real masks' faults. It tests the case, the frame, the file handling and the
run time, not the review. Result on a 4-core Linux machine (Dec 20, 2026):

| | Stand-in rebuild | Delivered |
| --- | --- | --- |
| Run time, all steps with 2 audit rounds and the coarse mesh | 5.5 min, 1.6 GB peak memory | |
| Segments / curves / junctions | 446 / 204 / 243 | 485 / 225 / 261 |
| Openings | 162 (y faces 89, x 45, z 28) | 186 (y 105, x 50, z 31) |
| Centerline to delivered, inside the image | median 0.31 µm, p95 0.80 µm | |
| Delivered centerline covered within 3 µm | 97.6% | |
| Diameter, rebuild / delivered | median 0.93 (0.87 to 1.03) | |
| Euler number, graph and coarse mesh | −244 both | −262 both |
| Tightest bend ratio | 1.68 | 1.35 |

The missing openings are mostly short exits (11 to 18 µm from a junction to a y face) and four short single vessels
across a box corner, which the stand-in draws only inside the image band. Whether the real masks give them back is
one of the things to check on the lab PC. The diameters come out about 7% lean, as on the synthetic test, because
the half-maximum reading of a soft edge sits inside the drawn tube.

## Edits replay: what is known

The edit files are in the same volume frame as the kit's pipeline (depth = slice × 1.5 µm, row, column, µm), so
they load unchanged. Whether they all match on the real masks has not been checked: the TIFFs were not available
when the kit was made. On the stand-in stack (tubes drawn from the delivered model, which has the crossings already
removed) 42 of the 103 edits found their place, because tubes of the delivered model fuse again where they pass
close; the others found nothing to act on, as expected there.
