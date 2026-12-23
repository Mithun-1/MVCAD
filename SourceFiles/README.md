# Put your TIFF files here

Make one folder per image stack, for example:

```
SourceFiles/
  Mouse3_Cortex/
    slice_001.tif
    slice_002.tif
    ...
```

One multi-page TIFF works too. With single slices, the file names must be in slice order. Then tell your agent the name
of the folder: [STARTING_PROMPT.md](../STARTING_PROMPT.md) has a prompt to copy.

MVCAD only reads your images. Git ignores them, and they are left out when the kit is packed into a zip.
