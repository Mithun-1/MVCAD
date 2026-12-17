# Centreline review brief (one region per reviewer)

Goal: the vessel network must match the raw two-photon image (a mouse-cortex plasma channel) and be usable for blood-flow CFD.
It becomes tubes swept along these centrelines, so what matters is: right connections, no invented vessels, no missed clear vessels,
no tangles, and every vessel that leaves the image doing so at the right face. Precision of a few um in position is handled later
(a later step smooths the paths, measures diameters, and makes exits square to the box).

Coordinates are image (z, y, x) in um = (slice, row, column). Volume 362 x 560 x 560. The left part (x < ~90) is dim.

## Tools (run from D:\Mithun_Files\Hernandez_Fig1_network\cfd_model\scripts)
- `python view.py OUT.png z0 z1 y0 y1 x0 x1 [NET.pkl]` : image projection, plain (left) and with the network (right); top row looks
  along depth, bottom row along y. Colour and small numbers = slice depth, circles = junctions, green stars = exits, dashed white =
  dead ends that were cut off. Use boxes of about 200 x 200 um and 30 to 50 um deep. Then Read the PNG.
- `work/missed.json` : clear vessel pieces of the image that the network does not cover, with their ends.
- `python s3_graph.py --edits ../edits/YOURNAME.json --out ../work/net_YOURNAME.pkl` : apply your edits and rebuild (about 10 s);
  then view with that pkl to check that each edit did what you meant. Check the printed counts: an edit that makes a dead end gets cut away.
- Raw volume: `work/raw_fixed.npy` (z,y,x). Read-only. Write only your own edits file, your own net_*.pkl and PNGs in checks/YOURNAME_*.png.

## Edits file: edits/YOURNAME.json, a JSON list, coordinates [z,y,x]
- {"op":"delete","at":[z,y,x],"why":"..."}               removes the segment (junction to junction) nearest the point
- {"op":"trace","pts":[[..],[..]],"why":"..."}            follows bright image between points; an end within 8 um (or one radius) of the network joins it
- {"op":"line","pts":[[..],..],"why":"..."}               straight lines between points (for wide vessels, where a traced path would wander)
To make a vessel exit, end it within about 5 um of the face. Edits are applied in order.

## Rules
- A dead end has no flow, so a vessel that neither continues nor leaves the image is pruned automatically. Do not add one.
- A vessel fading out with depth or at the dim left side is not a reason to invent a connection. Connect only what the image shows.
- Inside a wide vessel there must be one centreline, with side branches meeting it. Delete extra parallel paths, webs and false little exits.
- Vessels that merely pass close (different slices) must not be joined. Check the side view or thinner slabs before joining or cutting.
- Judge importance by size: get every vessel wider than ~8 um right first, then clear capillaries. Leave faint doubtful things as they are.
- Only make edits whose middle lies in your region. Record problems outside it in your report.
- Expect roughly 5 to 40 edits. Do not rewrite what is already right.

Final report (short): number of edits by type, the most important corrections, anything you were unsure of with its location.
