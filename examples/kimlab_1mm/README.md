# Kim lab 1 mm³ cortex block (Box B)

A 1000 µm cube of mouse somatosensory cortex, pia on top, from the Kim lab's FITC-filled whole-brain STPT data
(Wu et al., Cell Reports 2022; sample `20191212_UC_U504_C57J_FITC-fill_M_p67_optical`, channel 2,
1 x 1 µm pixels, 5 µm between slices). The region was picked by scoring about 290 pia-topped boxes in that
brain for how much of the labeled network is connected; Box B sits in the best strip, next to the earlier SSp1
trial box. Mithun approved it on 2026-12-23.

`boxB_frame.json` holds the box: the image region is 980 µm, so the 1000 µm domain leaves 10 µm on every face
for vessels to end flush (lab rule 5). Its top is 20 µm above the highest pia point; the pia plane tilts 12.9°
rostro-caudally and the box follows it.

```bash
# 1. raw crops from the Brain Image Library (about 240 slices, a few GB; can be rerun after a break)
python examples/kimlab_1mm/fetch_raw.py examples/kimlab_1mm/boxB_frame.json ../raw_boxB
# 2. 980 x 980 x 980 stack at 1 µm in the box frame
python examples/kimlab_1mm/make_stack.py examples/kimlab_1mm/boxB_frame.json ../raw_boxB SourceFiles/KimLab_U504_BoxB
# 3. the usual kit start
node mvcad.mjs init cases/KimLab_BoxB
python tools/stack_setup.py SourceFiles/KimLab_U504_BoxB --case cases/KimLab_BoxB --pixel 1 --spacing 1 --margin 10
```

Stack axes: columns along the cortical surface in the coronal plane, rows down into the tissue (row 0 is the pia
side), slices rostral. The raw images are a reference, not ground truth: the 5 µm steps fuse vessels that cross
close together, and the 50 µm physical sections leave faint steps (see the build guide's crossing rules).

### When the Brain Image Library download host is down

A copy of the same raw ch2 slices (compressed TIFFs, whole slices) can come from another share. Put the slices
Z1410 to Z1651 in one folder and crop them with `--local`:

```bash
python examples/kimlab_1mm/fetch_raw.py examples/kimlab_1mm/boxB_frame.json ../raw_boxB --local ../raw_boxB_full
```

### Step 01 on this data

Capillaries are about ten times dimmer than the penetrating vessels here, so the default Otsu level loses most of them.
Use the local rule, and compare Binary with the raw slice in the viewer before building:

```bash
python pipeline/run.py cases/KimLab_BoxB --step 01 --stack SourceFiles/KimLab_U504_BoxB --mode raw --detect local
```
