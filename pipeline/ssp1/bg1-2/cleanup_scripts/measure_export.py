# Executed inside apply_decisions.py (uses G, raw, edt, OUT, SHAPE, stats, log, on_face, plen).
# Diameters every 2 um: mask (2 x distance to wall - 1) and intensity FWHM on 12 rays perpendicular to the vessel
# (rays tilted > ~37 deg towards z skipped). Per segment: median away from the junctions.
nz, ny, nx = SHAPE


def _smooth(P, w=5):
    if len(P) < w + 2:
        return P
    k = np.ones(w) / w
    Q = np.vstack([np.convolve(np.pad(P[:, i], w // 2, mode="edge"), k, "valid") for i in range(3)]).T
    Q[0], Q[-1] = P[0], P[-1]
    return Q


def _resample(P, step):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    s = np.array([d[-1] / 2]) if d[-1] < step else np.arange(step / 2, d[-1], step)
    return np.vstack([np.interp(s, d, P[:, i]) for i in range(3)]).T, s, d[-1], d


eids = sorted(G.edges)
smP, samp, sarc, own, tang, slen = {}, [], [], [], [], {}
for e in eids:
    Q = _smooth(G.edges[e]["P"])
    smP[e] = Q
    S, s, L, d = _resample(Q, 2.0)
    slen[e] = L
    a = np.vstack([np.interp(np.clip(s - 3, 0, L), d, Q[:, k]) for k in range(3)]).T
    b = np.vstack([np.interp(np.clip(s + 3, 0, L), d, Q[:, k]) for k in range(3)]).T
    samp.append(S); sarc.append(s); own.append(np.full(len(S), e)); tang.append(b - a)
samp, sarc, own, tang = np.vstack(samp), np.concatenate(sarc), np.concatenate(own), np.vstack(tang)
tang /= np.maximum(np.linalg.norm(tang, axis=1, keepdims=True), 1e-6)
tang[np.linalg.norm(tang, axis=1) < 0.5] = [1, 0, 0]
iz = np.clip(np.round(samp).astype(int), 0, [nz - 1, ny - 1, nx - 1])
d_mask = 2 * edt[tuple(iz.T)] - 1
ref = np.where(np.abs(tang[:, 0:1]) < 0.9, np.array([[1.0, 0, 0]]), np.array([[0, 1.0, 0]]))
u = np.cross(tang, ref); u /= np.linalg.norm(u, axis=1, keepdims=True)
v = np.cross(tang, u)
ANG = np.linspace(0, 2 * np.pi, 12, endpoint=False)
R = np.arange(0, 20.01, 0.25)
d_fwhm = np.full(len(samp), np.nan)
for c0 in range(0, len(samp), 15000):
    p, uu, vv = samp[c0:c0 + 15000], u[c0:c0 + 15000], v[c0:c0 + 15000]
    dirs = np.cos(ANG)[None, :, None] * uu[:, None] + np.sin(ANG)[None, :, None] * vv[:, None]
    co = p[:, None, None, :] + dirs[:, :, None, :] * R[None, None, :, None]
    prof = ndimage.map_coordinates(raw, co.reshape(-1, 3).T, order=1, mode="nearest").reshape(co.shape[:3])
    peak = prof[:, :, :5].max(2); pk = prof[:, :, :5].argmax(2); bg = prof.min(2)
    half = bg + 0.5 * (peak - bg)
    below = (prof < half[:, :, None]) & (np.arange(len(R))[None, None, :] > pk[:, :, None])
    has = below.any(2)
    k = np.clip(np.where(has, below.argmax(2), 1), 1, len(R) - 1)
    p1 = np.take_along_axis(prof, (k - 1)[..., None], 2)[..., 0]
    p2 = np.take_along_axis(prof, k[..., None], 2)[..., 0]
    r = R[k - 1] + (p1 - half) / np.maximum(p1 - p2, 1e-6) * 0.25
    good = has & (np.abs(dirs[:, :, 0]) < 0.6) & (peak > bg)
    r = np.where(good, r, np.nan)
    with np.errstate(all="ignore"):
        d_fwhm[c0:c0 + 15000] = np.where(good.sum(1) >= 4, 2 * np.nanmedian(r, 1), np.nan)
log("diameters measured")


def _nr(n):
    z, y, x = np.clip(np.round(G.nodes[n]).astype(int), 0, [nz - 1, ny - 1, nx - 1])
    return float(edt[z, y, x])


rows, prow = [], []
oidx = defaultdict(list)
for i, e in enumerate(own):
    oidx[e].append(i)
for e in eids:
    d = G.edges[e]
    i = np.array(oidx[e])
    s = sarc[i]; L = slen[e]
    ra = _nr(d["a"]) if G.degree(d["a"]) > 1 else 0
    rb = _nr(d["b"]) if G.degree(d["b"]) > 1 else 0
    core = (s > ra + 1) & (s < L - rb - 1)
    use = i[core] if core.sum() >= 2 else i
    dm, df = d_mask[use], d_fwhm[use]
    Q = smP[e]
    chord = np.linalg.norm(Q[-1] - Q[0])
    fw = float(np.nanmedian(df)) if np.isfinite(df).any() else np.nan
    rows.append(dict(seg_id=e, node_a=d["a"], node_b=d["b"], length_um=round(L, 2),
                     diam_mask_um=round(float(np.median(dm)), 2), diam_fwhm_um=round(fw, 2) if np.isfinite(fw) else np.nan,
                     n_samples=len(use), mean_depth_um=round(float(Q[:, 0].mean()), 1),
                     tortuosity=round(L / chord, 3) if chord > 0 else np.nan,
                     touches_boundary=bool(on_face(G.nodes[d["a"]], 6) or on_face(G.nodes[d["b"]], 6)),
                     bridge_type=d["bridge"]))
    for j in i:
        prow.append((e, samp[j, 2], samp[j, 1], samp[j, 0], d_mask[j], d_fwhm[j]))
seg = pd.DataFrame(rows)
seg["diameter_um"] = seg["diam_fwhm_um"].fillna(seg["diam_mask_um"])
seg["class"] = np.where(seg["diameter_um"] >= 10, "large (>=10 um)", "capillary (<10 um)")
nod = pd.DataFrame([dict(node_id=n, x_um=round(G.nodes[n][2], 2), y_um=round(G.nodes[n][1], 2), depth_um=round(G.nodes[n][0], 2),
                         degree=G.degree(n),
                         kind="boundary" if on_face(G.nodes[n], 6) and G.degree(n) == 1 else ("end" if G.degree(n) == 1 else "junction"))
                    for n in sorted(G.adj)])
for e_, dm_ in zip(seg["seg_id"], seg["diameter_um"]):
    G.edges[int(e_)]["diam"] = float(dm_)
G.save(OUT / "graph_v1.pkl")
seg.to_csv(OUT / "network_segments.csv", index=False)
nod.to_csv(OUT / "network_nodes.csv", index=False)
pd.DataFrame(prow, columns=["seg_id", "x_um", "y_um", "depth_um", "diam_mask_um", "diam_fwhm_um"]).round(2).to_csv(
    OUT / "network_centerline_points.csv", index=False)
allP, lines, o = [], [], 0
for e in eids:
    Q = smP[e]
    allP.append(np.c_[Q[:, 2], Q[:, 1], -Q[:, 0]]); lines.append(np.r_[len(Q), np.arange(o, o + len(Q))]); o += len(Q)
allP = np.vstack(allP)
with open(OUT / "network_centerlines.vtk", "w") as f:
    f.write("# vtk DataFile Version 3.0\ncleaned vessel centrelines, mouse 745 (um; z = -depth)\nASCII\nDATASET POLYDATA\n")
    f.write(f"POINTS {len(allP)} float\n"); np.savetxt(f, allP, fmt="%.2f")
    f.write(f"LINES {len(lines)} {sum(len(l) for l in lines)}\n")
    for l in lines:
        f.write(" ".join(map(str, l)) + "\n")
    f.write(f"CELL_DATA {len(lines)}\nSCALARS diameter_um float 1\nLOOKUP_TABLE default\n"); np.savetxt(f, seg["diameter_um"].values, fmt="%.2f")
    f.write("SCALARS length_um float 1\nLOOKUP_TABLE default\n"); np.savetxt(f, seg["length_um"].values, fmt="%.2f")

cap = seg[seg["diameter_um"] < 10]
inner_ends = int(((nod["kind"] == "end")).sum())
summary = dict(review_stats={k: int(v) for k, v in stats.items()}, segments=len(seg), nodes=len(nod),
               total_length_mm=round(seg["length_um"].sum() / 1000, 1),
               median_segment_length_um=round(float(seg["length_um"].median()), 1),
               mean_segment_length_um=round(float(seg["length_um"].mean()), 1),
               node_degrees={int(k): int(v) for k, v in nod["degree"].value_counts().sort_index().items()},
               boundary_ends=int((nod["kind"] == "boundary").sum()), dead_ends_inside=inner_ends,
               capillary_diam_fwhm_mean_um=round(float(cap["diam_fwhm_um"].mean()), 2),
               capillary_diam_fwhm_median_um=round(float(cap["diam_fwhm_um"].median()), 2),
               segments_with_image_path_bridge=int(seg["bridge_type"].str.contains("image_path").sum()))
(OUT / "network_summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))

# 3D figure
from mpl_toolkits.mplot3d.art3d import Line3DCollection

cmap = plt.get_cmap("turbo"); norm = plt.Normalize(3, 15)
dia = seg["diameter_um"].values
segsP = [smP[e] for e in eids]
fig = plt.figure(figsize=(24, 8.5), facecolor="black")
for k, (el, az, ti) in enumerate([(90, -90, "Top view"), (0, -90, "Side view"), (22, -60, "Oblique view")]):
    ax = fig.add_axes([0.005 + k * 0.31, 0.02, 0.32, 0.88], projection="3d", facecolor="black")
    od = np.argsort(dia)
    ax.add_collection3d(Line3DCollection([np.c_[segsP[i][:, 2], ny - segsP[i][:, 1], -segsP[i][:, 0]] for i in od],
                                         colors=cmap(norm(dia[od])), linewidths=np.clip(dia[od] / 6, 0.4, 3)), autolim=False)
    ax.set_xlim(0, nx); ax.set_ylim(0, ny); ax.set_zlim(-nz, 0)
    ax.view_init(elev=el, azim=az); ax.set_box_aspect((nx, ny, nz), zoom=1.35 if k else 1.25)
    ax.set_axis_off(); ax.set_title(ti, color="white", fontsize=14)
cax = fig.add_axes([0.945, 0.2, 0.01, 0.55])
cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), cax=cax)
cb.set_label("segment diameter (µm, FWHM)", color="white"); cb.ax.yaxis.set_tick_params(color="white", labelcolor="white")
fig.suptitle(f"Cleaned centreline network: {len(seg):,} segments, {seg['length_um'].sum() / 1000:.0f} mm, "
             f"{inner_ends} dead ends inside the volume", color="white", fontsize=14)
fig.savefig(OUT / "network_3D_by_diameter.png", dpi=110, facecolor="black"); plt.close(fig)

fig, ax = plt.subplots(1, 2, figsize=(14, 5))
ax[0].hist(seg["diameter_um"], bins=np.arange(0, 30.5, 0.5), weights=seg["length_um"] / 1000, color="#4c72b0")
ax[0].axvline(6.3, color="k", ls="--"); ax[0].axvline(5.8, color="k", ls=":")
ax[0].set_xlabel("segment diameter (µm)"); ax[0].set_ylabel("vessel length (mm)"); ax[0].set_title("Diameter (length-weighted); paper 6.3 / 5.8 µm")
ax[1].hist(seg["length_um"], bins=np.arange(0, 300, 5), color="#777")
ax[1].set_xlabel("segment length (µm)"); ax[1].set_title(f"Segment lengths (median {seg['length_um'].median():.0f} µm)")
fig.tight_layout(); fig.savefig(OUT / "network_diameter_stats.png", dpi=110); plt.close(fig)

# viewer
pos, sid = [], []
for i, e in enumerate(eids):
    Q = smP[e][:: max(1, len(smP[e]) // 60)] if len(smP[e]) > 120 else smP[e]
    if len(Q) < 2:
        continue
    A = np.c_[Q[:-1, 2] - nx / 2, nz / 2 - Q[:-1, 0], Q[:-1, 1] - ny / 2]
    B = np.c_[Q[1:, 2] - nx / 2, nz / 2 - Q[1:, 0], Q[1:, 1] - ny / 2]
    pos.append(np.stack([A, B], 1).reshape(-1, 3)); sid.append(np.full(2 * len(A), i))
pos = np.vstack(pos).astype(np.float32); sid = np.concatenate(sid)
b64 = lambda a: base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()
st = dict(nx=nx, ny=ny, nz=nz, nseg=len(seg), length_mm=summary["total_length_mm"], capd=summary["capillary_diam_fwhm_mean_um"])
html = ((Path(__file__).parent if "__file__" in dir() else Path(r"D:\Mithun_Files\Hernandez_Fig1_network\cleanup\scripts"))
        .joinpath("network_viewer_template.html").read_text(encoding="utf-8")
        .replace("__POS__", b64(pos)).replace("__DIA__", b64(dia[sid].astype(np.float32))).replace("__STATS__", json.dumps(st)))
(OUT / "network_3D_viewer.html").write_text(html, encoding="utf-8")
log("export done")
