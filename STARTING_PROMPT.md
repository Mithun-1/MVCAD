# Starting prompt

1. Put your TIFF files in a folder inside `SourceFiles/`, for example `SourceFiles/Mouse3_Cortex/`.
2. Open your coding agent in this folder (the one with `AGENTS.md` in it).
3. Copy the prompt, fill in the parts in [brackets], and send it.

## The prompt

```
Use MVCAD in this directory to build a CFD-ready model from the TIFF files in SourceFiles/[folder].

Pixel size: [...] µm per pixel. Slice spacing: [...] µm.
Images: [raw microscope brightness, or an already segmented black and white mask]. Vessel channel: [2, or "only one channel"].
Arteries and veins: [what you know, for example "the wide vessel at the top left is an artery", or "not known"].

First read AGENTS.md and docs/HOW_TO_BUILD_GEOMETRY.md: how to use MVCAD, and the rules for CFD-ready geometry.
Start the viewer now so that I can follow your work, and keep the message board up to date.
If something above is missing or does not match the files, ask me before you build on it.
Stop when the model is ready for my review. Do not start the full build until I say the geometry is right.
```

## What to fill in

| Part | Why it matters | If you do not know |
| --- | --- | --- |
| Pixel size and slice spacing | They set every length and diameter in the model. A wrong slice spacing makes vessels flat or stretched | Say so. The agent looks in the files, and asks you if they do not say it. Mark a guess with "about" |
| Raw or mask | Raw images have to be segmented first | Leave it out: the agent looks at the grey levels |
| Vessel channel | A wrong channel gives a model of something else | Leave it out: the agent shows you what it found |
| Arteries and veins | They decide the flow direction, and with it the diameters | "Not known": the agent proposes them, and you check them in the viewer |

You set the domain (Lx, L\*, Nx, Ny, Nz) and the mesh size in the viewer, in the **Domain** panel. If you already know
them, add them to the prompt.

## An example

> Use MVCAD in this directory to build a CFD-ready model from the TIFF files in SourceFiles/Armaan_TiffFiles.
>
> Pixel size: 1 µm per pixel. Slice spacing: about 1.6 µm. Images: already segmented mask, only one channel.
> Arteries and veins: not known.
>
> First read AGENTS.md and docs/HOW_TO_BUILD_GEOMETRY.md: how to use MVCAD, and the rules for CFD-ready geometry.
> Start the viewer now so that I can follow your work, and keep the message board up to date.
> If something above is missing or does not match the files, ask me before you build on it.
> Stop when the model is ready for my review. Do not start the full build until I say the geometry is right.

## Later on

| When | Say |
| --- | --- |
| You planted flags or made edits in the viewer | `Work on my open flags and edits in cases/[name], then tell me what changed.` |
| You come back later, or use another agent | `Read AGENTS.md and pick up cases/[name].` |
| The geometry is right | `The geometry in cases/[name] is right. Build the full model, check it, and report the results.` |
