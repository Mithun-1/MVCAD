// Native surface kernel for whole vessel networks.
//
// The wall is the zero level of one distance function: every vessel is a swept circle with a smooth
// radius law, and vessels that meet at a joint are blended with a rolling ball of the joint's radius.
// The level set is polygonised, remeshed to even triangles and every vertex is put back on the exact
// wall, so there is no Boolean union, no separate fillet step and no seam between pieces.
//
// usage: network IN.net OUT.surf|- SIZE [--refine] [--threads N] [--title TEXT]
//        [--inp FILE] [--dat FILE] [--openings FILE.csv] [--spots]
// SIZE is the mean triangle side. --refine meshes at twice that and splits every triangle into four, which
// is faster for very large meshes. --spots lists places where the surface is poor.
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <utility>
#include <vector>

using std::vector;
struct V3 {
  double x = 0, y = 0, z = 0;
  double &operator[](int k) { return (&x)[k]; }
  double operator[](int k) const { return (&x)[k]; }
};
static inline V3 operator+(V3 a, V3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
static inline V3 operator-(V3 a, V3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
static inline V3 operator*(V3 a, double s) { return {a.x * s, a.y * s, a.z * s}; }
static inline double dot(V3 a, V3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static inline V3 cross(V3 a, V3 b) {
  return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x};
}
static inline double norm(V3 a) { return std::sqrt(dot(a, a)); }
static V3 unit(V3 a) {
  double n = norm(a);
  return n > 1e-300 ? a * (1 / n) : a;
}
static inline double clamp01(double t) { return t < 0 ? 0 : t > 1 ? 1 : t; }
static double smooth5(double t) {
  t = clamp01(t);
  return t * t * t * (10 + t * (6 * t - 15));
}
static double smooth3(double t) {
  t = clamp01(t);
  return t * t * (3 - 2 * t);
}

static int threads = 4;
static std::chrono::steady_clock::time_point t0;
template <class... A> static void say(const char *f, A... a) {
  printf("%7.1fs  ", std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count());
  printf(f, a...);
  printf("\n");
  fflush(stdout);
}
template <class F> static void parallel(int64_t n, int64_t grain, F f) {
  std::atomic<int64_t> next{0};
  auto run = [&](int id) {
    for (;;) {
      int64_t a = next.fetch_add(grain);
      if (a >= n) return;
      f(a, std::min(n, a + grain), id);
    }
  };
  vector<std::thread> pool;
  for (int i = 1; i < threads; i++) pool.emplace_back(run, i);
  run(0);
  for (auto &t : pool) t.join();
}
[[noreturn]] static void fail(const char *why) {
  fprintf(stderr, "network: %s\n", why);
  exit(2);
}

// ---------------------------------------------------------------- input
struct Joint {
  int id, strand, sample, kind;  // kind 0 = passes through, 1 = starts here, 2 = ends here
};
struct Strand {
  vector<V3> p, t;
  vector<double> s, r;
  double first = 0, last = 0;  // radius at the two ends
};
static V3 box;
static vector<Strand> strands;
static vector<Joint> joints;
static vector<double> rounding;  // ball radius per joint id
static vector<V3> openAt;        // the open ends, in the order the openings are numbered
static const double OVERHANG = 6, SAMPLE = 1;

template <class T> static vector<T> read(FILE *f, size_t n) {
  vector<T> v(n);
  if (n && fread(v.data(), sizeof(T), n, f) != n) fail("the input file is incomplete");
  return v;
}
static vector<V3> tangents(const vector<V3> &p, const vector<double> &s) {  // of the parabola through three neighbours
  int m = (int)p.size();
  vector<V3> t(m);
  for (int i = 0; i < m; i++) {
    if (i == 0) t[i] = unit(p[1] - p[0]);
    else if (i == m - 1) t[i] = unit(p[i] - p[i - 1]);
    else {
      double a = s[i] - s[i - 1], c = s[i + 1] - s[i];
      t[i] = unit((p[i] - p[i - 1]) * (c / a) + (p[i + 1] - p[i]) * (a / c));
    }
  }
  return t;
}
static vector<double> lengths(const vector<V3> &p) {
  vector<double> s(p.size(), 0);
  for (size_t i = 1; i < p.size(); i++) {
    s[i] = s[i - 1] + norm(p[i] - p[i - 1]);
    if (!(s[i] > s[i - 1])) fail("a vessel has two points in the same place");
  }
  return s;
}
static V3 onCurve(const V3 &a, const V3 &b, const V3 &ta, const V3 &tb, double h, double t) {
  double t2 = t * t, t3 = t2 * t;
  return a * (2 * t3 - 3 * t2 + 1) + ta * (h * (t3 - 2 * t2 + t)) + b * (3 * t2 - 2 * t3) + tb * (h * (t3 - t2));
}
// File: "MVNET2\r\n", int32 counts (vessels, points, joints, openings), double box size, then
//   int32 first point of each vessel (+ end), int32 joint of each point (-1 none), int32 flags (1 = straight span in),
//   int32 openings (vessel, 0 start / 1 end), zero padding to 8 bytes,
//   double x y z radius per point (radius of the span that ends there), double ball radius per joint.
static void load(const char *path) {
  FILE *f = fopen(path, "rb");
  if (!f) fail("cannot open the input file");
  char magic[8];
  if (fread(magic, 1, 8, f) != 8 || memcmp(magic, "MVNET2\r\n", 8)) fail("not a network file");
  auto n = read<int32_t>(f, 4);
  auto b = read<double>(f, 3);
  box = {b[0], b[1], b[2]};
  auto off = read<int32_t>(f, n[0] + 1);
  auto jn = read<int32_t>(f, n[1]);
  auto fl = read<int32_t>(f, n[1]);
  auto oe = read<int32_t>(f, (size_t)n[3] * 2);
  if ((n[0] + 1 + 2 * (size_t)n[1] + 2 * (size_t)n[3]) % 2) read<int32_t>(f, 1);
  auto pts = read<double>(f, (size_t)n[1] * 4);
  rounding = read<double>(f, n[2]);
  fclose(f);
  vector<int> ends(n[0], 0);
  for (int e = 0; e < n[3]; e++) {
    int k = oe[2 * e], i = oe[2 * e + 1] ? off[k + 1] - 1 : off[k];
    ends[k] |= oe[2 * e + 1] ? 2 : 1;
    openAt.push_back({pts[4 * i], pts[4 * i + 1], pts[4 * i + 2]});
  }
  strands.resize(n[0]);
  for (int k = 0; k < n[0]; k++) {
    auto &S = strands[k];
    int m = off[k + 1] - off[k], i0 = off[k];
    if (m < 2) fail("a vessel has no length");
    vector<V3> q(m);
    for (int i = 0; i < m; i++) q[i] = {pts[4 * (i0 + i)], pts[4 * (i0 + i) + 1], pts[4 * (i0 + i) + 2]};
    auto s = lengths(q);
    auto t = tangents(q, s);
    // An open end meets its box face squarely and runs straight on past it.
    auto square = [&](V3 u) {
      int ax = 0;
      for (int c = 1; c < 3; c++)
        if (std::fabs(u[c]) > std::fabs(u[ax])) ax = c;
      V3 d{};
      d[ax] = u[ax] > 0 ? 1 : -1;
      return d;
    };
    if (ends[k] & 1) t[0] = square(t[0]);
    if (ends[k] & 2) t[m - 1] = square(t[m - 1]);
    auto radius = [&](int i) { return pts[4 * (i0 + i) + 3]; };
    struct Step {
      int at;
      double to;
    };
    vector<Step> steps;
    auto put = [&](V3 x, double r) { S.p.push_back(x), S.r.push_back(r); };
    if (ends[k] & 1)
      for (double h = OVERHANG; h > .1; h -= .75) put(q[0] - t[0] * h, radius(1));
    for (int i = 0; i < m; i++) {
      double in = i ? radius(i) : radius(1), out = i + 1 < m ? radius(i + 1) : in;
      if (!(in > 0) || !(out > 0)) fail("a vessel has no diameter");
      int j = jn[i0 + i];
      if (i) {
        double h = s[i] - s[i - 1], from = jn[i0 + i - 1] >= 0 || i == 1 ? in : .5 * (radius(i - 1) + in);
        double to = j >= 0 || i + 1 == m ? in : .5 * (in + out);
        int parts = std::max(1, (int)std::ceil(h / SAMPLE));
        for (int c = 1; c < parts; c++) {
          double w = (double)c / parts;
          V3 x = fl[i0 + i] & 1 ? q[i - 1] + (q[i] - q[i - 1]) * w : onCurve(q[i - 1], q[i], t[i - 1], t[i], h, w);
          put(x, from + (to - from) * w);
        }
      }
      if (j >= 0) {
        if (j >= n[2]) fail("a joint number is out of range");
        joints.push_back({j, k, (int)S.p.size(), i == 0 ? 1 : i + 1 == m ? 2 : 0});
        if (i && i + 1 < m) steps.push_back({(int)S.p.size(), out});
      }
      put(q[i], j >= 0 || i + 1 == m || !i ? in : .5 * (in + out));
    }
    if (ends[k] & 2)
      for (double h = .75; h < OVERHANG + .1; h += .75) put(q[m - 1] + t[m - 1] * h, radius(m - 1));
    S.s = lengths(S.p);
    S.t = tangents(S.p, S.s);
    S.first = S.r.front(), S.last = S.r.back();
    // A change of radius at a joint becomes a smooth transition centred on it.
    vector<double> change(S.p.size(), 0);
    for (size_t z = 0; z < steps.size(); z++) {
      int at = steps[z].at;
      double a = S.r[at], c = steps[z].to, s0 = S.s[at];
      if (std::fabs(a - c) < 1e-9) continue;
      double la = s0 - (z ? S.s[steps[z - 1].at] : 0), lb = (z + 1 < steps.size() ? S.s[steps[z + 1].at] : S.s.back()) - s0;
      double want = std::max(1.6 * (a + c), 9 * std::fabs(a - c)) / 2;
      double ha = std::min(want, .48 * la), hb = std::min(want, .48 * lb);
      for (size_t i = 0; i < S.p.size(); i++)
        if (S.s[i] > s0 - ha && S.s[i] < s0 + hb)
          change[i] += (c - a) * (smooth5((S.s[i] - s0 + ha) / (ha + hb)) - ((int)i > at ? 1 : 0));
    }
    for (size_t i = 0; i < S.p.size(); i++) S.r[i] += change[i];
  }
}

// ---------------------------------------------------------------- distance field
struct Near {
  double d, s;
  V3 n;
};
static void hermite(const Strand &S, int i, double t, V3 &c, V3 &c1, V3 &c2) {
  double h = S.s[i + 1] - S.s[i], t2 = t * t, t3 = t2 * t;
  V3 a = S.p[i], b = S.p[i + 1], u = S.t[i] * h, v = S.t[i + 1] * h;
  c = a * (2 * t3 - 3 * t2 + 1) + u * (t3 - 2 * t2 + t) + b * (3 * t2 - 2 * t3) + v * (t3 - t2);
  c1 = a * (6 * t2 - 6 * t) + u * (3 * t2 - 4 * t + 1) + b * (6 * t - 6 * t2) + v * (3 * t2 - 2 * t);
  c2 = a * (12 * t - 6) + u * (6 * t - 4) + b * (6 - 12 * t) + v * (6 * t - 2);
}
static Near closest(const Strand &S, const int *list, int count, V3 x) {
  double best = 1e300, t = 0;
  int i = list[0];
  for (int q = 0; q < count; q++) {
    V3 d = S.p[list[q] + 1] - S.p[list[q]], e = x - S.p[list[q]];
    double u = clamp01(dot(e, d) / dot(d, d));
    V3 g = e - d * u;
    double m = dot(g, g);
    if (m < best) best = m, t = u, i = list[q];
  }
  V3 c, c1, c2;
  for (int it = 0; it < 4; it++) {  // Newton on the smooth centreline, walking over sample points if needed
    hermite(S, i, t, c, c1, c2);
    V3 e = c - x;
    double g = dot(e, c1), k = dot(c1, c1) + dot(e, c2);
    if (k <= 1e-12) break;
    double q = t - g / k;
    if (q < 0 && i > 0) i--, t = std::max(0., 1 + q);
    else if (q > 1 && i + 2 < (int)S.p.size()) i++, t = std::min(1., q - 1);
    else {
      double z = clamp01(q), move = std::fabs(z - t);
      t = z;
      if (move < 1e-7) break;
    }
  }
  hermite(S, i, t, c, c1, c2);
  V3 e = x - c;
  double m = norm(e), h = S.s[i + 1] - S.s[i];
  return {m - (S.r[i] + (S.r[i + 1] - S.r[i]) * t), S.s[i] + h * t, m > 1e-9 ? e * (1 / m) : V3{0, 0, 1}};
}

// Where each vessel takes part in a joint, and how the rounding fades along it:
// full rounding on [from, to], none once `fade` further away.
struct Part {
  int cluster, strand;
  double from, to, fade, radius;
};
static vector<Part> parts;
static vector<vector<int>> partsOf;
static double rhoMax = 0;
static const double REACH = 1.5;  // walls up to this many ball radii away take part, as `facing` is never below -1/2

static vector<int> rangeOf(const Strand &S, double a, double b) {
  vector<int> v;
  for (int i = 0; i + 1 < (int)S.p.size(); i++)
    if (S.s[i + 1] >= a && S.s[i] <= b) v.push_back(i);
  return v;
}
static void buildJoints() {
  int nj = (int)rounding.size();
  vector<vector<Joint>> at(nj);
  for (auto &j : joints) at[j.id].push_back(j);
  // A branch that is wider than the vessel it joins starts just inside that vessel's wall.
  int pinched = 0;
  for (auto &J : at) {
    double trunk = 0;
    for (auto &j : J)
      if (!j.kind) trunk = std::max(trunk, strands[j.strand].r[j.sample]);
    if (trunk <= 0) continue;
    for (auto &j : J) {
      if (!j.kind) continue;
      auto &S = strands[j.strand];
      double s0 = S.s[j.sample], end = j.kind == 1 ? S.first : S.last, lim = .96 * trunk;
      if (end <= lim) continue;
      pinched++;
      double len = std::min(S.s.back() * .9, 1.5 * trunk + 2 * end), in = std::min(.6 * trunk, .5 * len);
      for (size_t i = 0; i < S.p.size(); i++) {
        double u = std::fabs(S.s[i] - s0);
        if (u < len) S.r[i] = std::min(S.r[i], lim + (end - lim) * smooth5((u - in) / (len - in)));
      }
    }
  }
  if (pinched) say("%d branches are wider than the vessel they join and narrow at the root", pinched);
  vector<double> crotch(joints.size(), 0), reach(nj, 8);
  for (size_t q = 0; q < joints.size(); q++) {  // distance at which a branch has left the other vessels
    auto &j = joints[q];
    auto &S = strands[j.strand];
    double widest = 0;
    for (auto &o : at[j.id]) widest = std::max(widest, strands[o.strand].r[o.sample]);
    reach[j.id] = std::max(reach[j.id], 2 * widest);
    if (!j.kind) continue;
    double far = widest;
    for (auto &o : at[j.id]) {
      if (o.strand == j.strand) continue;
      auto &T = strands[o.strand];
      auto seg = rangeOf(T, T.s[o.sample] - 70, T.s[o.sample] + 70);
      int dir = j.kind == 1 ? 1 : -1;
      for (int i = j.sample; i >= 0 && i < (int)S.p.size(); i += dir) {
        double u = std::fabs(S.s[i] - S.s[j.sample]);
        if (u > 60) break;
        if (u > far) far = u;
        if (u > .5 * widest && closest(T, seg.data(), (int)seg.size(), S.p[i]).d > S.r[i]) break;
      }
    }
    crotch[q] = far;
    reach[j.id] = std::max(reach[j.id], far);
  }
  // Joints that sit close together on one vessel share their rounding.
  vector<int> up(nj);
  for (int i = 0; i < nj; i++) up[i] = i;
  auto root = [&](int i) {
    while (up[i] != i) i = up[i] = up[up[i]];
    return i;
  };
  vector<vector<Joint>> on(strands.size());
  vector<double> side(nj, 0), wide(nj, 0);
  for (auto &j : joints) {
    wide[j.id] = std::max(wide[j.id], strands[j.strand].r[j.sample]);
    on[j.strand].push_back(j);
    if (j.kind) side[j.id] = std::max(side[j.id], strands[j.strand].r[j.sample]);
  }
  for (size_t k = 0; k < strands.size(); k++) {
    auto &L = on[k];
    auto &S = strands[k];
    std::sort(L.begin(), L.end(), [](const Joint &a, const Joint &b) { return a.sample < b.sample; });
    for (size_t i = 0; i + 1 < L.size(); i++) {
      double gap = S.s[L[i + 1].sample] - S.s[L[i].sample];
      // a branch leaves through the wall of the vessel it joins, so that radius counts there
      double ra = L[i].kind ? wide[L[i].id] : side[L[i].id], rb = L[i + 1].kind ? wide[L[i + 1].id] : side[L[i + 1].id];
      if (gap < ra + rb + std::max(rounding[L[i].id], rounding[L[i + 1].id])) up[root(L[i].id)] = root(L[i + 1].id);
    }
  }
  partsOf.assign(strands.size(), {});
  for (size_t q = 0; q < joints.size(); q++) {
    auto &j = joints[q];
    auto &S = strands[j.strand];
    double rho = rounding[j.id], r = S.r[j.sample], s = S.s[j.sample];
    if (rho <= 0) continue;
    rhoMax = std::max(rhoMax, rho);
    Part p{root(j.id), j.strand, s, s, r + 2 * rho, rho};
    if (j.kind == 1) p.from = -1e9, p.to = s + crotch[q];
    else if (j.kind == 2) p.from = s - crotch[q], p.to = 1e9;
    else p.from = s - reach[j.id] - r - rho, p.to = s + reach[j.id] + r + rho;
    partsOf[j.strand].push_back((int)parts.size());
    parts.push_back(p);
  }
}

// Segments that can matter inside each cell of a coarse grid.
static const double CELL = 4;
static int grid[3];
static vector<int64_t> cellStart;
struct Entry {
  int strand, seg;
};
static vector<Entry> entries;
static void buildGrid() {
  for (int k = 0; k < 3; k++) grid[k] = (int)std::ceil(box[k] / CELL) + 1;
  size_t n = (size_t)grid[0] * grid[1] * grid[2];
  double pad = CELL * std::sqrt(3.) / 2 + std::max(2., REACH * rhoMax) + .3;
  auto visit = [&](auto f) {
    for (int k = 0; k < (int)strands.size(); k++) {
      auto &S = strands[k];
      for (int i = 0; i + 1 < (int)S.p.size(); i++) {
        double R = std::max(S.r[i], S.r[i + 1]) + pad;
        V3 a = S.p[i], d = S.p[i + 1] - a;
        int lo[3], hi[3];
        for (int c = 0; c < 3; c++) {
          lo[c] = std::max(0, (int)std::floor((std::min(a[c], a[c] + d[c]) - R) / CELL));
          hi[c] = std::min(grid[c] - 1, (int)std::floor((std::max(a[c], a[c] + d[c]) + R) / CELL));
        }
        double dd = dot(d, d);
        for (int z = lo[2]; z <= hi[2]; z++)
          for (int y = lo[1]; y <= hi[1]; y++)
            for (int x = lo[0]; x <= hi[0]; x++) {
              V3 e = V3{(x + .5) * CELL, (y + .5) * CELL, (z + .5) * CELL} - a, q = e - d * clamp01(dot(e, d) / dd);
              if (dot(q, q) < R * R) f(((size_t)z * grid[1] + y) * grid[0] + x, k, i);
            }
      }
    }
  };
  cellStart.assign(n + 1, 0);
  visit([&](size_t c, int, int) { cellStart[c + 1]++; });
  for (size_t i = 0; i < n; i++) cellStart[i + 1] += cellStart[i];
  entries.resize(cellStart[n]);
  auto at = cellStart;
  visit([&](size_t c, int k, int i) { entries[at[c]++] = {k, i}; });
}

// Smallest |v| with n_i . v >= u_i for every wall within reach: the ball that touches them all.
// Walls that face each other count as less opposed than they are, so a ball rounds the crotch between two
// vessels but does not fill the gap where they run side by side.
static inline double facing(V3 a, V3 b) {
  double c = dot(a, b);
  return c < 0 ? c + c * c / 2 : c;
}
static bool pairBlend(double ua, V3 na, double ub, V3 nb, double &len, V3 &v) {
  double c = std::min(.97, facing(na, nb)), q = 1 - c * c;
  double la = (ua - c * ub) / q, lb = (ub - c * ua) / q;
  if (la <= 0 || lb <= 0) return false;
  v = na * la + nb * lb;
  len = std::sqrt(std::max(0., la * ua + lb * ub));
  return true;
}
static bool tripleBlend(const double *u, const V3 *n, double &len, V3 &v) {
  double a = facing(n[0], n[1]), b = facing(n[0], n[2]), c = facing(n[1], n[2]), e = 1.02;
  double det = e * (e * e - c * c) - a * (a * e - c * b) + b * (a * c - e * b);
  if (det < .02) return false;
  double l0 = (u[0] * (e * e - c * c) - a * (u[1] * e - c * u[2]) + b * (u[1] * c - e * u[2])) / det;
  double l1 = (e * (u[1] * e - c * u[2]) - u[0] * (a * e - c * b) + b * (a * u[2] - u[1] * b)) / det;
  double l2 = (e * (e * u[2] - c * u[1]) - a * (a * u[2] - u[1] * b) + u[0] * (a * c - e * b)) / det;
  if (l0 <= 0 || l1 <= 0 || l2 <= 0) return false;
  v = n[0] * l0 + n[1] * l1 + n[2] * l2;
  len = std::sqrt(std::max(0., l0 * u[0] + l1 * u[1] + l2 * u[2]));
  return true;
}
static double field(V3 x, V3 &n, bool *blended = nullptr) {
  int c[3];
  if (blended) *blended = false;
  for (int k = 0; k < 3; k++) c[k] = std::max(0, std::min(grid[k] - 1, (int)(x[k] / CELL)));
  size_t id = ((size_t)c[2] * grid[1] + c[1]) * grid[0] + c[0];
  int64_t a = cellStart[id], b = cellStart[id + 1];
  double best = 1e9;
  n = {0, 0, 1};
  struct Wall {
    int cluster, strand;
    double d, rho;
    V3 n;
  } W[24];
  int nw = 0, list[4096];
  while (a < b) {
    int k = entries[a].strand, m = 0;
    while (a < b && entries[a].strand == k) {
      if (m < 4096) list[m++] = entries[a].seg;
      a++;
    }
    Near q = closest(strands[k], list, m, x);
    if (q.d < best) best = q.d, n = q.n;
    if (q.d >= REACH * rhoMax) continue;
    for (int i : partsOf[k]) {
      auto &p = parts[i];
      double out = std::max(p.from - q.s, q.s - p.to), w = out <= 0 ? 1 : 1 - smooth3(out / p.fade);
      if (w <= 0) continue;
      int z = 0;
      while (z < nw && !(W[z].cluster == p.cluster && W[z].strand == k)) z++;
      if (z < nw) W[z].rho = std::max(W[z].rho, p.radius * w);
      else if (nw < 24) W[nw++] = {p.cluster, k, q.d, p.radius * w, q.n};
    }
  }
  if (nw < 2) return best;
  double face = 1e9;  // openings stay round: no rounding right at a box face
  for (int k = 0; k < 3; k++) face = std::min(face, std::min(x[k], box[k] - x[k]));
  face = smooth3((face - .6) / 3);
  if (face <= 0) return best;
  for (int i = 0; i < nw; i++)
    for (int j = 0; j < i; j++) {
      if (W[i].cluster != W[j].cluster) continue;
      double rho = std::min(W[i].rho, W[j].rho) * face, ua = rho - W[i].d, ub = rho - W[j].d, len;
      if (rho < .02 || (ua <= 0 && ub <= 0)) continue;
      V3 v;
      if (pairBlend(ua, W[i].n, ub, W[j].n, len, v) && rho - len < best) {
        best = rho - len, n = unit(v);
        if (blended) *blended = true;
      }
      for (int k = 0; k < j; k++) {
        if (W[k].cluster != W[i].cluster) continue;
        double r3 = std::min(rho, W[k].rho * face), u[3] = {r3 - W[i].d, r3 - W[j].d, r3 - W[k].d};
        V3 m[3] = {W[i].n, W[j].n, W[k].n};
        if (tripleBlend(u, m, len, v) && r3 - len < best) {
          best = r3 - len, n = unit(v);
          if (blended) *blended = true;
        }
      }
    }
  return best;
}
// Field value with its true gradient. A single vessel wall has a unit normal; where walls are blended the
// normals turn from point to point as well, so the slope is measured.
static double wall(V3 x, V3 &g) {
  bool blended;
  double d = field(x, g, &blended);
  if (!blended) return d;
  const double h = 2e-3;
  V3 n;
  for (int k = 0; k < 3; k++) {
    V3 a = x, b = x;
    a[k] -= h, b[k] += h;
    g[k] = (field(b, n) - field(a, n)) / (2 * h);
  }
  double m = norm(g);
  if (m < .2) field(x, g);
  else if (m > 12) g = g * (12 / m);
  return d;
}

// ---------------------------------------------------------------- mesh
static vector<V3> X;
static vector<int> T, O;      // corners, opposite corner (-1 at an opening)
static vector<int> corner;    // one corner per vertex
static vector<uint8_t> face;  // 0 inside, 1..6 = on a box face
static inline int nextc(int c) { return c % 3 == 2 ? c - 2 : c + 1; }
static inline int prevc(int c) { return c % 3 ? c - 1 : c + 2; }
static inline bool dead(int c) { return T[c] < 0; }

// Loops of crossed edges for each sign pattern of a cube; inside corners stay apart on ambiguous faces,
// so neighbouring cubes always agree. A loop is cut into a fan of triangles, from a corner where no cut runs along a
// cube face: on a face that two walls cross the neighbour could draw the same cut, and four triangles would meet there.
static vector<vector<int>> cubeTable() {
  static const int E[12][2] = {{0, 1}, {2, 3}, {4, 5}, {6, 7}, {0, 2}, {1, 3}, {4, 6}, {5, 7}, {0, 4}, {1, 5}, {2, 6}, {3, 7}};
  static const int Q[6][4] = {{0, 4, 6, 2}, {1, 3, 7, 5}, {0, 1, 5, 4}, {2, 6, 7, 3}, {0, 2, 3, 1}, {4, 5, 7, 6}};
  auto edge = [&](int a, int b) {
    for (int e = 0; e < 12; e++)
      if ((E[e][0] == a && E[e][1] == b) || (E[e][0] == b && E[e][1] == a)) return e;
    return -1;
  };
  vector<vector<int>> out(256);
  for (int m = 1; m < 255; m++) {
    int to[12];
    std::fill(to, to + 12, -1);
    auto in = [&](int c) { return (m >> c & 1) != 0; };
    for (auto &q : Q)
      for (int i = 0; i < 4; i++) {
        if (!in(q[i]) || in(q[(i + 1) % 4])) continue;  // edge i leaves the inside
        int k = i;
        do k = (k + 3) % 4;
        while (in(q[k]) || !in(q[(k + 1) % 4]));  // the edge where this run of inside corners began
        to[edge(q[k], q[(k + 1) % 4])] = edge(q[i], q[(i + 1) % 4]);
      }
    bool seen[12] = {};
    for (int e = 0; e < 12; e++) {
      if (to[e] < 0 || seen[e]) continue;
      vector<int> loop;
      for (int c = e; !seen[c]; c = to[c]) seen[c] = true, loop.push_back(c);
      auto onFace = [&](int a, int b) {
        for (auto &q : Q) {
          int hits = 0;
          for (int i = 0; i < 4; i++) {
            int f = edge(q[i], q[(i + 1) % 4]);
            hits += (f == a) + (f == b);
          }
          if (hits == 2) return true;
        }
        return false;
      };
      auto clean = [&] {
        for (size_t i = 2; i + 1 < loop.size(); i++)
          if (onFace(loop[0], loop[i])) return false;
        return true;
      };
      for (size_t turn = 0; turn < loop.size() && !clean(); turn++) std::rotate(loop.begin(), loop.begin() + 1, loop.end());
      for (size_t i = 1; i + 1 < loop.size(); i++) {
        out[m].push_back(loop[0]);
        out[m].push_back(loop[i]);
        out[m].push_back(loop[i + 1]);
      }
    }
  }
  return out;
}
static void polygonise(double h) {
  auto table = cubeTable();
  int N[3];
  double H[3];
  for (int k = 0; k < 3; k++) N[k] = (int)std::ceil(box[k] / h - 1e-9), H[k] = box[k] / N[k];
  int nx = N[0] + 1, ny = N[1] + 1, nz = N[2] + 1;
  size_t plane = (size_t)nx * ny;
  const int BATCH = 48;
  vector<float> F((BATCH + 1) * plane);
  vector<int> idx[2][3];  // vertex on the x, y, z edge leaving each grid node, for two planes
  for (auto &a : idx)
    for (auto &b : a) b.assign(plane, -1);
  auto pos = [&](int i, int j, int k) {
    return V3{i == N[0] ? box.x : i * H[0], j == N[1] ? box.y : j * H[1], k == N[2] ? box.z : k * H[2]};
  };
  auto cut = [&](V3 a, V3 b, float u, float v) {
    X.push_back(a + (b - a) * ((double)u / ((double)u - v)));
    return (int)X.size() - 1;
  };
  auto flat = [&](int k, const float *g, vector<int> *id) {
    for (int j = 0; j < ny; j++)
      for (int i = 0; i < nx; i++) {
        size_t c = (size_t)j * nx + i;
        id[0][c] = i + 1 < nx && (g[c] < 0) != (g[c + 1] < 0) ? cut(pos(i, j, k), pos(i + 1, j, k), g[c], g[c + 1]) : -1;
        id[1][c] = j + 1 < ny && (g[c] < 0) != (g[c + nx] < 0) ? cut(pos(i, j, k), pos(i, j + 1, k), g[c], g[c + nx]) : -1;
      }
  };
  for (int z0 = 0; z0 < nz - 1; z0 += BATCH) {
    int first = z0 ? z0 + 1 : 0, last = std::min(nz - 1, z0 + BATCH);
    if (z0) std::copy(F.begin() + BATCH * plane, F.end(), F.begin());
    parallel((int64_t)(last - first + 1) * ny, 16, [&](int64_t a, int64_t b, int) {
      for (int64_t q = a; q < b; q++) {
        int k = first + (int)(q / ny), j = (int)(q % ny);
        float *f = &F[(k - z0) * plane + (size_t)j * nx];
        for (int i = 0; i < nx; i++) {
          V3 n;
          f[i] = (float)field(pos(i, j, k), n);
          if (f[i] == 0) f[i] = 1e-9f;
        }
      }
    });
    for (int k = z0; k < last; k++) {
      const float *f = &F[(k - z0) * plane], *g = f + plane;
      auto &cur = idx[k & 1], &nxt = idx[~k & 1];
      if (!k) flat(0, f, cur);
      flat(k + 1, g, nxt);
      for (int j = 0; j < ny; j++)
        for (int i = 0; i < nx; i++) {
          size_t c = (size_t)j * nx + i;
          cur[2][c] = (f[c] < 0) != (g[c] < 0) ? cut(pos(i, j, k), pos(i, j, k + 1), f[c], g[c]) : -1;
        }
      for (int j = 0; j + 1 < ny; j++)
        for (int i = 0; i + 1 < nx; i++) {
          size_t c = (size_t)j * nx + i, d = c + nx;
          int m = (f[c] < 0) | (f[c + 1] < 0) << 1 | (f[d] < 0) << 2 | (f[d + 1] < 0) << 3 | (g[c] < 0) << 4 |
                  (g[c + 1] < 0) << 5 | (g[d] < 0) << 6 | (g[d + 1] < 0) << 7;
          if (!m || m == 255) continue;
          int id[12] = {cur[0][c], cur[0][d], nxt[0][c], nxt[0][d], cur[1][c], cur[1][c + 1],
                        nxt[1][c], nxt[1][c + 1], cur[2][c], cur[2][c + 1], cur[2][d], cur[2][d + 1]};
          for (int e : table[m]) T.push_back(id[e]);
        }
    }
  }
  if (T.empty()) fail("nothing to mesh");
  double side = 0;  // normals point out of the vessel
  for (size_t t = 0; t < T.size(); t += 3 * 997) {
    V3 n;
    field(X[T[t]], n);
    side += dot(cross(X[T[t + 1]] - X[T[t]], X[T[t + 2]] - X[T[t]]), n);
  }
  if (side < 0)
    for (size_t t = 0; t < T.size(); t += 3) std::swap(T[t + 1], T[t + 2]);
}
static void link() {  // opposite corners
  size_t n = T.size();
  O.assign(n, -1);
  vector<int64_t> start(X.size() + 1, 0);
  auto low = [&](int c) { return std::min(T[nextc(c)], T[prevc(c)]); };
  auto high = [&](int c) { return std::max(T[nextc(c)], T[prevc(c)]); };
  for (size_t c = 0; c < n; c++) start[low((int)c) + 1]++;
  for (size_t i = 0; i < X.size(); i++) start[i + 1] += start[i];
  vector<int> list(n);
  {
    auto at = start;
    for (size_t c = 0; c < n; c++) list[at[low((int)c)]++] = (int)c;
  }
  std::atomic<int64_t> bad{0}, where{-1};
  parallel((int64_t)X.size(), 65536, [&](int64_t a, int64_t b, int) {
    for (int64_t v = a; v < b; v++)
      for (int64_t i = start[v]; i < start[v + 1]; i++) {
        int c = list[i], w = high(c), hits = 0;
        for (int64_t j = start[v]; j < start[v + 1]; j++)
          if (j != i && high(list[j]) == w) hits++, O[c] = list[j];
        if (hits > 1 || (hits && T[nextc(c)] != T[prevc(O[c])])) bad++, where = v;
      }
  });
  if (bad) {
    V3 x = X[where];
    say("%lld edges do not join two triangles, one of them at %.1f %.1f %.1f", (long long)bad, x.x, x.y, x.z);
    fail("the surface is not a clean sheet; use a smaller size");
  }
  corner.assign(X.size(), -1);
  for (size_t c = 0; c < n; c++) corner[T[c]] = (int)c;
}
static void findFaces() {  // which box face each opening vertex lies on
  face.assign(X.size(), 0);
  for (size_t c = 0; c < T.size(); c++) {
    if (O[c] >= 0) continue;
    int a = T[nextc((int)c)], b = T[prevc((int)c)], hit = 0;
    for (int k = 0; k < 3; k++)
      for (int s = 0; s < 2; s++) {
        double w = s ? box[k] : 0;
        if (std::fabs(X[a][k] - w) < 1e-9 && std::fabs(X[b][k] - w) < 1e-9) hit = 1 + 2 * k + s;
      }
    if (!hit) fail("the surface has an edge that is not on a box face");
    face[a] = face[b] = (uint8_t)hit;
  }
}
// Corners of v in order round the fan. On an opening the first corner's previous vertex and the
// last corner's next vertex are the neighbours along the opening.
static int ring(int v, int *cs, int cap, bool &open) {
  int c = corner[v], first = c, n = 0;
  open = false;
  for (;;) {
    int o = O[nextc(c)];
    if (o < 0) {
      open = true;
      break;
    }
    c = nextc(o);
    if (c == first) break;
    if (++n > 4000) fail("broken fan");
  }
  n = 0;
  first = c;
  for (;;) {
    if (n < cap) cs[n] = c;
    n++;
    int o = O[prevc(c)];
    if (o < 0) break;
    c = prevc(o);
    if (c == first) break;
    if (n > 4000) fail("broken fan");
  }
  return n;
}
static V3 putBack(V3 x, int f, int steps = 6) {
  V3 g;
  int ax = f ? (f - 1) / 2 : -1;
  double before = 1e9;
  V3 from = x;
  for (int i = 0; i < steps; i++) {
    double d = wall(x, g);
    if (d > 50) break;
    if (std::fabs(d) > before) {  // overshot: halve the last step
      x = (x + from) * .5;
      continue;
    }
    before = std::fabs(d), from = x;
    if (before < 1e-6) break;
    if (f) g[ax] = 0;
    double m = dot(g, g);
    if (m < .05) break;
    V3 step = g * (d / m);
    double l = norm(step);
    x = x - (l > .4 ? step * (.4 / l) : step);
    for (int k = 0; k < 3; k++)
      if (k != ax) x[k] = std::max(1e-3, std::min(box[k] - 1e-3, x[k]));
  }
  return x;
}
static void relax(int rounds, double weight) {
  vector<V3> Y(X.size());
  for (int r = 0; r < rounds; r++) {
    parallel((int64_t)X.size(), 4096, [&](int64_t a, int64_t b, int) {
      int cs[64];
      for (int64_t v = a; v < b; v++) {
        Y[v] = X[v];
        if (corner[v] < 0) continue;
        bool open;
        int n = ring((int)v, cs, 64, open);
        if (n > 64) continue;
        V3 m{}, nn{};
        if (open) m = (X[T[prevc(cs[0])]] + X[T[nextc(cs[n - 1])]]) * .5;
        else {
          double w = 0;
          for (int i = 0; i < n; i++) {
            V3 p = X[T[nextc(cs[i])]], q = X[T[prevc(cs[i])]], c = cross(p - X[v], q - X[v]);
            double ar = norm(c);
            m = m + (X[v] + p + q) * (ar / 3), w += ar, nn = nn + c;
          }
          if (w <= 0) continue;
          m = m * (1 / w);
          nn = unit(nn);
        }
        V3 d = (m - X[v]) * weight;
        if (!open) d = d - nn * dot(d, nn);
        V3 y = putBack(X[v] + d, face[v], 4);
        bool ok = true;  // never turn a triangle over
        for (int i = 0; i < n && ok; i++) {
          V3 p = X[T[nextc(cs[i])]], q = X[T[prevc(cs[i])]];
          V3 o = cross(p - X[v], q - X[v]), z = cross(p - y, q - y);
          if (dot(o, z) < .25 * norm(o) * norm(z) || norm(z) < .05 * norm(o)) ok = false;
        }
        if (ok) Y[v] = y;
      }
    });
    X.swap(Y);
  }
}
static inline double len2(int a, int b) {
  V3 d = X[a] - X[b];
  return dot(d, d);
}
static inline void join(int a, int b) {
  O[a] = b;
  if (b >= 0) O[b] = a;
}
static int64_t splitLong(double lim) {
  int64_t done = 0;
  double L2 = lim * lim;
  size_t n = T.size();
  auto longest = [&](int k) {
    double e = len2(T[nextc(k)], T[prevc(k)]);
    return e >= len2(T[k], T[nextc(k)]) * .999 && e >= len2(T[k], T[prevc(k)]) * .999;
  };
  for (size_t c0 = 0; c0 < n; c0++) {
    int c = (int)c0;
    if (dead(c)) continue;
    int o = O[c], a = T[nextc(c)], b = T[prevc(c)];
    if ((o >= 0 && o < c) || len2(a, b) <= L2) continue;
    if (!longest(c) && (o < 0 || !longest(o))) continue;
    int f = o < 0 ? face[a] : 0, v = (int)X.size(), p = T[c];
    X.push_back(putBack((X[a] + X[b]) * .5, f));
    face.push_back((uint8_t)f);
    corner.push_back(-1);
    // (p,a,b) -> (p,a,v) + (p,v,b)
    int cn = nextc(c), cp = prevc(c), t = (int)T.size(), ob = O[cn];
    T[cp] = v;
    for (int q : {p, v, b}) T.push_back(q), O.push_back(-1);
    join(t + 1, ob);
    join(cn, t + 2);
    corner[v] = cp, corner[b] = t + 2, corner[p] = c;
    if (o >= 0) {  // (q,b,a) -> (q,b,v) + (q,v,a)
      int q = T[o], on = nextc(o), op = prevc(o), u = (int)T.size(), oa = O[on];
      T[op] = v;
      for (int w : {q, v, a}) T.push_back(w), O.push_back(-1);
      join(u + 1, oa);
      join(on, u + 2);
      join(c, u);
      join(o, t);
      corner[a] = cn, corner[q] = o;
    }
    done++;
  }
  return done;
}
static int64_t collapseShort(double lim, double longest) {
  int64_t done = 0;
  double L2 = lim * lim, M2 = longest * longest;
  int ca[96], cb[96], tmp[96];
  for (size_t c0 = 0; c0 < T.size(); c0++) {
    int c = (int)c0;
    if (dead(c)) continue;
    int a = T[nextc(c)], b = T[prevc(c)], o = O[c];
    if (len2(a, b) >= L2) continue;
    if (o >= 0 && face[a] && face[b]) continue;  // would fold an opening
    if (face[a] && !face[b]) std::swap(a, b);    // a goes, b stays
    bool oa, ob;
    int na = ring(a, ca, 96, oa), nb = ring(b, cb, 96, ob);
    if (na > 90 || nb > 90 || (oa && o >= 0)) continue;
    // the two ends may share only the tips of the triangles on this side
    int va[100], ma = 0, shared = 0;
    for (int i = 0; i < na; i++) va[ma++] = T[nextc(ca[i])];
    if (oa) va[ma++] = T[prevc(ca[0])];
    auto has = [&](int v) {
      for (int i = 0; i < ma; i++)
        if (va[i] == v) return 1;
      return 0;
    };
    for (int i = 0; i < nb; i++) shared += has(T[nextc(cb[i])]);
    if (ob) shared += has(T[prevc(cb[0])]);
    if (shared != (o < 0 ? 1 : 2)) continue;
    bool small = false, to;
    for (int k : {c, o})
      if (k >= 0 && ring(T[k], tmp, 96, to) < (to ? 3 : 4)) small = true;
    if (small) continue;
    V3 y = face[b] && !oa ? X[b] : putBack((X[a] + X[b]) * .5, face[b]), n;
    wall(y, n);
    n = unit(n);
    bool ok = true;
    auto test = [&](int *cs, int count, int w) {
      for (int i = 0; i < count && ok; i++) {
        int p = T[nextc(cs[i])], q = T[prevc(cs[i])];
        if (p == w || q == w) continue;
        V3 d = X[p] - y, e = X[q] - y, now = cross(d, e);
        double m = std::max(std::max(dot(d, d), dot(e, e)), len2(p, q)), ar = norm(now);
        if (m > M2 || dot(now, n) < .35 * ar || ar < .1 * m) ok = false;
      }
    };
    test(ca, na, b);
    test(cb, nb, a);
    if (!ok) continue;
    for (int i = 0; i < na; i++) T[ca[i]] = b;
    X[b] = y;
    int gone[2] = {c - c % 3, o < 0 ? -1 : o - o % 3};
    auto live = [&](int k) { return k - k % 3 != gone[0] && k - k % 3 != gone[1]; };
    for (int k : {c, o}) {
      if (k < 0) continue;
      int u = O[nextc(k)], w = O[prevc(k)], v = T[k];
      if (u >= 0) O[u] = w;
      if (w >= 0) O[w] = u;
      int z = u >= 0 ? u : w;
      if (z >= 0) corner[v] = T[nextc(z)] == v ? nextc(z) : prevc(z);
    }
    int hold = -1;
    for (int i = 0; i < na && hold < 0; i++)
      if (live(ca[i])) hold = ca[i];
    for (int i = 0; i < nb && hold < 0; i++)
      if (live(cb[i])) hold = cb[i];
    corner[b] = hold;
    corner[a] = -1;
    for (int k : gone)
      if (k >= 0)
        for (int i = 0; i < 3; i++) T[k + i] = O[k + i] = -1;
    done++;
  }
  return done;
}
static double cot(V3 a, V3 b) { return dot(a, b) / std::max(norm(cross(a, b)), 1e-12); }
static int64_t flips(int passes) {
  int64_t total = 0;
  for (int r = 0; r < passes; r++) {
    int64_t done = 0;
    for (size_t c0 = 0; c0 < T.size(); c0++) {
      int c = (int)c0, o = dead(c) ? -1 : O[c];
      if (o < c) continue;
      int p = T[c], a = T[nextc(c)], b = T[prevc(c)], q = T[o];
      if (cot(X[a] - X[p], X[b] - X[p]) + cot(X[a] - X[q], X[b] - X[q]) > -.02) continue;
      V3 n1 = cross(X[a] - X[p], X[b] - X[p]), n2 = cross(X[b] - X[q], X[a] - X[q]), n = n1 + n2;
      V3 m1 = cross(X[a] - X[p], X[q] - X[p]), m2 = cross(X[q] - X[p], X[b] - X[p]);
      double z = norm(m1) * norm(m2);
      if (z < 1e-16 || dot(m1, m2) < .7 * z || dot(n, m1) <= 0 || dot(n, m2) <= 0) continue;
      bool open, seen = false;
      int cs[96], k = ring(p, cs, 96, open);
      for (int i = 0; i < std::min(k, 96); i++)
        if (T[nextc(cs[i])] == q || T[prevc(cs[i])] == q) seen = true;
      if (seen || k > 11 || ring(q, cs, 96, open) > 11) continue;
      if (ring(a, cs, 96, open) < (open ? 3 : 5)) continue;
      if (ring(b, cs, 96, open) < (open ? 3 : 5)) continue;
      // (p,a,b),(q,b,a) -> (p,a,q),(q,b,p)
      int cn = nextc(c), cp = prevc(c), on = nextc(o), op = prevc(o), pb = O[cn], qa = O[on];
      T[cp] = q;
      T[op] = p;
      join(c, qa);
      join(o, pb);
      join(cn, on);
      corner[p] = c, corner[q] = o, corner[a] = cn, corner[b] = on;
      done++;
    }
    total += done;
    if (done < (int64_t)T.size() / 300000 + 1) break;
  }
  return total;
}
// In a few tight crotches the exact wall has a crease finer than the mesh. Smooth the mesh itself there:
// vertices off the wall or on an edge that turns more than 50 degrees, and the rings around them.
static int64_t polish() {
  vector<uint8_t> flag(X.size(), 0);
  parallel((int64_t)X.size(), 4096, [&](int64_t a, int64_t b, int) {
    for (int64_t v = a; v < b; v++) {
      V3 g;
      if (std::fabs(wall(X[v], g)) / std::max(.2, norm(g)) > .01) flag[v] = 1;
    }
  });
  auto normal = [&](int t) { return cross(X[T[t + 1]] - X[T[t]], X[T[t + 2]] - X[T[t]]); };
  for (size_t c = 0; c < T.size(); c++) {
    int o = O[c];
    if (o < (int)c) continue;
    V3 n = normal((int)c - (int)c % 3), m = normal(o - o % 3);
    if (dot(n, m) < .643 * norm(n) * norm(m)) flag[T[nextc((int)c)]] = flag[T[prevc((int)c)]] = 1;
  }
  int64_t count = 0;
  for (uint8_t f : flag) count += f;
  if (!count) return 0;
  const int RINGS = 7;
  for (int r = 1; r < RINGS; r++)
    for (size_t t = 0; t < T.size(); t += 3) {
      bool hit = false;
      for (int i = 0; i < 3; i++) hit |= flag[T[t + i]] == r;
      if (hit)
        for (int i = 0; i < 3; i++)
          if (!flag[T[t + i]]) flag[T[t + i]] = (uint8_t)(r + 1);
    }
  vector<int> list;
  for (size_t v = 0; v < X.size(); v++)
    if (flag[v] && !face[v]) list.push_back((int)v);
  vector<V3> Y(list.size());
  for (int it = 0; it < 24; it++) {
    for (size_t i = 0; i < list.size(); i++) {
      int cs[64], v = list[i];
      bool open;
      int n = ring(v, cs, 64, open);
      Y[i] = X[v];
      if (open || n > 64) continue;
      V3 m{};
      for (int k = 0; k < n; k++) m = m + X[T[nextc(cs[k])]] * (1. / n);
      Y[i] = X[v] + (m - X[v]) * (.6 * (RINGS + 1 - flag[v]) / RINGS);
    }
    for (size_t i = 0; i < list.size(); i++) X[list[i]] = Y[i];
  }
  return count;
}
static void compact() {
  size_t n = 0;
  vector<int> tri(T.size() / 3, -1);
  for (size_t t = 0; t < tri.size(); t++)
    if (T[3 * t] >= 0) tri[t] = (int)n++;
  for (size_t t = 0; t < tri.size(); t++)
    if (tri[t] >= 0)
      for (int i = 0; i < 3; i++) {
        int o = O[3 * t + i];
        T[3 * (size_t)tri[t] + i] = T[3 * t + i];
        O[3 * (size_t)tri[t] + i] = o < 0 ? -1 : 3 * tri[o / 3] + o % 3;
      }
  T.resize(3 * n), O.resize(3 * n);
  vector<int> id(X.size(), -1);
  size_t m = 0;
  for (int v : T) id[v] = 0;
  for (size_t v = 0; v < X.size(); v++)
    if (!id[v]) id[v] = (int)m, X[m] = X[v], face[m] = face[v], m++;
  X.resize(m), face.resize(m);
  for (int &v : T) v = id[v];
  corner.assign(m, -1);
  for (size_t c = 0; c < T.size(); c++) corner[T[c]] = (int)c;
}
static void refineOnce() {  // every triangle into four, new vertices on the exact wall
  size_t n = T.size(), v0 = X.size();
  vector<int> mid(n, -1), old;
  vector<std::pair<int, int>> ends;
  for (size_t c = 0; c < n; c++) {
    int o = O[c];
    if (o >= 0 && o < (int)c) {
      mid[c] = mid[o];
      continue;
    }
    mid[c] = (int)(v0 + ends.size());
    ends.push_back({T[nextc((int)c)], T[prevc((int)c)]});
    face.push_back(o < 0 ? face[T[nextc((int)c)]] : 0);
  }
  X.resize(v0 + ends.size());
  parallel((int64_t)ends.size(), 4096, [&](int64_t a, int64_t b, int) {
    for (int64_t i = a; i < b; i++) X[v0 + i] = putBack((X[ends[i].first] + X[ends[i].second]) * .5, face[v0 + i]);
  });
  old.swap(T);
  T.resize(4 * n);
  for (size_t t = 0; t < n / 3; t++) {
    int a = old[3 * t], b = old[3 * t + 1], c = old[3 * t + 2], u = mid[3 * t], v = mid[3 * t + 1], w = mid[3 * t + 2];
    int q[12] = {a, w, v, w, b, u, v, u, c, u, v, w};
    std::copy(q, q + 12, &T[12 * t]);
  }
  link();
}

// ---------------------------------------------------------------- report and output
struct Opening {
  vector<int> v;
  int face = 0;
  V3 centre;
  double area = 0;
};
static vector<Opening> openings() {
  vector<Opening> out;
  vector<int> next(X.size(), -1);
  for (size_t c = 0; c < T.size(); c++)
    if (O[c] < 0) next[T[nextc((int)c)]] = T[prevc((int)c)];
  for (size_t v = 0; v < X.size(); v++) {
    if (next[v] < 0) continue;
    Opening q;
    q.face = face[v];
    for (int i = (int)v; next[i] >= 0;) {
      q.v.push_back(i);
      int j = next[i];
      next[i] = -1;
      i = j;
    }
    V3 m{}, A{};
    for (int i : q.v) m = m + X[i] * (1. / q.v.size());
    double w = 0;
    for (size_t i = 0; i < q.v.size(); i++) {
      V3 a = X[q.v[i]] - m, b = X[q.v[(i + 1) % q.v.size()]] - m;
      double z = cross(a, b)[(q.face - 1) / 2];
      w += z, A = A + (a + b) * (z / 3), q.area += z / 2;
    }
    q.centre = m + A * (1 / w);
    q.area = std::fabs(q.area);
    out.push_back(std::move(q));
  }
  // number them as the open ends were given
  vector<Opening> sorted;
  vector<bool> used(out.size());
  for (auto &p : openAt) {
    int k = -1;
    for (size_t i = 0; i < out.size(); i++)
      if (!used[i] && (k < 0 || norm(out[i].centre - p) < norm(out[k].centre - p))) k = (int)i;
    if (k < 0 || norm(out[k].centre - p) > 1) {
      fprintf(stderr, "network: no clean opening at %.2f %.2f %.2f\n", p.x, p.y, p.z);
      continue;
    }
    used[k] = true;
    sorted.push_back(std::move(out[k]));
  }
  if (sorted.size() != openAt.size() || sorted.size() != out.size()) {
    fprintf(stderr, "network: %zu openings in the surface, %zu expected\n", out.size(), openAt.size());
    exit(3);
  }
  return sorted;
}
static void report(const char *what) {
  size_t n = T.size() / 3;
  vector<double> lo(threads, 1e9), hi(threads, 0), off(threads, 0), sum(threads, 0), big(threads, 0);
  vector<int64_t> bad(threads, 0);
  parallel((int64_t)n, 65536, [&](int64_t a, int64_t b, int id) {
    for (int64_t t = a; t < b; t++) {
      double g = 180;
      for (int i = 0; i < 3; i++) {
        V3 p = X[T[3 * t + i]], u = X[T[3 * t + (i + 1) % 3]] - p, v = X[T[3 * t + (i + 2) % 3]] - p;
        double an = std::atan2(norm(cross(u, v)), dot(u, v)) * 57.29577951308232, l = norm(u);
        g = std::min(g, an), hi[id] = std::max(hi[id], an), sum[id] += l, big[id] = std::max(big[id], l);
      }
      lo[id] = std::min(lo[id], g);
      if (g < 25) bad[id]++;
    }
  });
  parallel((int64_t)X.size(), 16384, [&](int64_t a, int64_t b, int id) {
    V3 m;
    for (int64_t v = a; v < b; v += 7) off[id] = std::max(off[id], std::fabs(wall(X[v], m)) / std::max(.2, norm(m)));
  });
  double s = 0;
  int64_t k = 0, sides = 0;
  for (double v : sum) s += v;
  for (auto v : bad) k += v;
  for (int o : O) sides += o < 0;
  int64_t edges = ((int64_t)T.size() + sides) / 2;
  auto top = [](const vector<double> &v) { return *std::max_element(v.begin(), v.end()); };
  say("%s: %zu triangles, mean side %.3f, longest %.3f, angles %.1f to %.1f (%lld under 25), off the wall by at most %.4f, Euler %lld",
      what, n, s / (3. * n), top(big), *std::min_element(lo.begin(), lo.end()), top(hi), (long long)k, top(off),
      (long long)X.size() - edges + (long long)n);
}
// Where the surface is poor, for checking: vertices off the wall, needle triangles and folds, one line per spot.
static void spots() {
  struct Spot {
    V3 x;
    double worst;
    int n, why;
  };
  vector<Spot> list;
  auto add = [&](V3 x, double w, int why) {
    for (auto &s : list)
      if (s.why == why && norm(s.x - x) < 5) {
        s.n++;
        if (w > s.worst) s.worst = w, s.x = x;
        return;
      }
    list.push_back({x, w, 1, why});
  };
  for (size_t v = 0; v < X.size(); v++) {
    V3 n;
    double d = std::fabs(wall(X[v], n)) / std::max(.2, norm(n));
    if (d > .02) add(X[v], d, 0);
  }
  for (size_t t = 0; t < T.size(); t += 3) {
    V3 a = X[T[t]], b = X[T[t + 1]], c = X[T[t + 2]], n = cross(b - a, c - a);
    double l = std::max(std::max(dot(b - a, b - a), dot(c - b, c - b)), dot(a - c, a - c)), q = norm(n) / l;
    if (q < .2) add(a, 1 - q, 1);
    for (int i = 0; i < 3; i++) {
      int o = O[t + i];
      if (o < (int)t) continue;
      V3 m = cross(X[T[nextc(o)]] - X[T[o]], X[T[prevc(o)]] - X[T[o]]);
      double turn = std::atan2(norm(cross(n, m)), dot(n, m)) * 57.29577951308232;
      if (turn > 60) add(a, turn, 2);
    }
  }
  static const char *WHY[3] = {"off the wall", "thin triangle", "sharp turn"};
  std::sort(list.begin(), list.end(), [](const Spot &a, const Spot &b) { return a.why != b.why ? a.why < b.why : a.n > b.n; });
  for (auto &s : list) printf("spot %s %.2f %.2f %.2f worst %.3f count %d\n", WHY[s.why], s.x.x, s.x.y, s.x.z, s.worst, s.n);
}
static vector<int> pieces(int &count) {  // connected piece of every vertex, largest first
  vector<int> up(X.size());
  for (size_t i = 0; i < up.size(); i++) up[i] = (int)i;
  auto root = [&](int i) {
    while (up[i] != i) i = up[i] = up[up[i]];
    return i;
  };
  for (size_t c = 0; c < T.size(); c++) {
    int a = root(T[c]), b = root(T[nextc((int)c)]);
    if (a != b) up[std::max(a, b)] = std::min(a, b);
  }
  vector<int> size(X.size(), 0), order;
  for (size_t i = 0; i < up.size(); i++) size[up[i] = root((int)i)]++;
  for (size_t i = 0; i < up.size(); i++)
    if (up[i] == (int)i) order.push_back((int)i);
  std::sort(order.begin(), order.end(), [&](int a, int b) { return size[a] > size[b]; });
  vector<int> rank(X.size(), 0);
  for (size_t i = 0; i < order.size(); i++) rank[order[i]] = (int)i;
  for (auto &r : up) r = rank[r];
  count = (int)order.size();
  return up;
}
static void save(const char *path, const vector<Opening> &op, const vector<int> &piece) {
  FILE *f = fopen(path, "wb");
  if (!f) fail("cannot write the surface file");
  int64_t total = 0;
  for (auto &o : op) total += o.v.size();
  int64_t h[4] = {(int64_t)X.size(), (int64_t)T.size() / 3, (int64_t)op.size(), total};
  fwrite("MVSURF1\n", 1, 8, f);
  fwrite(h, 8, 4, f);
  fwrite(X.data(), 24, X.size(), f);
  for (auto &o : op) {
    double d[4] = {o.centre.x, o.centre.y, o.centre.z, o.area};
    fwrite(d, 8, 4, f);
  }
  for (auto &o : op) {
    int32_t q[4] = {o.face, (int32_t)o.v.size(), piece[o.v[0]], 0};
    fwrite(q, 4, 4, f);
  }
  fwrite(T.data(), 4, T.size(), f);
  for (auto &o : op) fwrite(o.v.data(), 4, o.v.size(), f);
  if (fclose(f)) fail("the surface file was not written completely");
}
static const char *NAME[7] = {"", "Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax"};
template <class F> static void lines(FILE *f, int64_t n, F line) {  // text is made in parallel, written in order
  const int64_t B = 100000, K = threads * 2;
  for (int64_t a = 0; a < n; a += B * K) {
    int64_t k = std::min(K, (n - a + B - 1) / B);
    vector<std::string> s(k);
    parallel(k, 1, [&](int64_t i, int64_t, int) {
      char buf[200];
      s[i].reserve(B * 48);
      for (int64_t q = a + i * B; q < std::min(n, a + (i + 1) * B); q++) s[i].append(buf, line(buf, q));
    });
    for (auto &z : s)
      if (fwrite(z.data(), 1, z.size(), f) != z.size()) fail("the disk is full");
  }
}
static FILE *create(const char *path) {
  FILE *f = fopen(path, "wb");
  if (!f) fail("cannot write an output file");
  return f;
}
static void finish(FILE *f) {
  if (fclose(f)) fail("an output file was not written completely");
}
// Abaqus-style surface mesh as CFD tools read it: one element set per connected piece, one node set per opening.
static void saveInp(const char *path, const char *title, const vector<Opening> &op, const vector<int> &piece, int count) {
  FILE *f = create(path);
  fprintf(f, "*Heading\n %s, surface mesh, box %g x %g x %g\n*NODE\n", title, box.x, box.y, box.z);
  lines(f, (int64_t)X.size(), [&](char *b, int64_t i) {
    return snprintf(b, 200, "%lld, %.8g, %.8g, %.8g\n", (long long)i + 1, X[i].x, X[i].y, X[i].z);
  });
  fprintf(f, "******* E L E M E N T S *************\n");
  int64_t id = 1;
  for (int p = 0; p < count; p++) {
    vector<int> list;
    for (size_t t = 0; t < T.size() / 3; t++)
      if (piece[T[3 * t]] == p) list.push_back((int)t);
    fprintf(f, "*ELEMENT, type=CPS3, ELSET=Surface%d\n", p + 1);
    lines(f, (int64_t)list.size(), [&](char *b, int64_t i) {
      const int *t = &T[3 * (size_t)list[i]];
      return snprintf(b, 200, "%lld, %d, %d, %d\n", (long long)(id + i), t[0] + 1, t[1] + 1, t[2] + 1);
    });
    id += (int64_t)list.size();
  }
  for (size_t q = 0; q < op.size(); q++) {
    auto &v = op[q].v;
    fprintf(f, "*NSET,NSET=Opening%zu_%s\n", q + 1, NAME[op[q].face]);
    for (size_t i = 0; i < v.size(); i++) fprintf(f, "%d, %s", v[i] + 1, i % 10 == 9 || i + 1 == v.size() ? "\n" : "");
  }
  finish(f);
}
static void saveDat(const char *path, const char *title) {  // Tecplot, with the force columns the lab's layouts expect
  FILE *f = create(path);
  fprintf(f, "TITLE = \"%s\"\nVARIABLES = \"X\",\"Y\",\"Z\" \"fadx\" \"fady\" \"fadz\"\n", title);
  fprintf(f, "ZONE N=%zu,E=%zu, F=FEPOINT ET=TRIANGLE\nSTRANDID = 0, SOLUTIONTIME=0\n", X.size(), T.size() / 3);
  lines(f, (int64_t)X.size(), [&](char *b, int64_t i) {
    return snprintf(b, 200, "%.12e %.12e %.12e 0.000000000000e+00 0.000000000000e+00 0.000000000000e+00\n", X[i].x, X[i].y, X[i].z);
  });
  lines(f, (int64_t)T.size() / 3, [&](char *b, int64_t i) {
    return snprintf(b, 200, "%d %d %d\n", T[3 * i] + 1, T[3 * i + 1] + 1, T[3 * i + 2] + 1);
  });
  finish(f);
}
static void saveOpenings(const char *path, const vector<Opening> &op, const vector<int> &piece) {
  FILE *f = create(path);
  fprintf(f, "opening,face,x_um,y_um,z_um,diameter_um,area_um2,piece,ring_nodes\n");
  for (size_t q = 0; q < op.size(); q++) {
    auto &o = op[q];
    fprintf(f, "%zu,%s,%.3f,%.3f,%.3f,%.3f,%.3f,%d,%zu\n", q + 1, NAME[o.face], o.centre.x, o.centre.y, o.centre.z,
            2 * std::sqrt(o.area / 3.141592653589793), o.area, piece[o.v[0]] + 1, o.v.size());
  }
  finish(f);
}

int main(int argc, char **argv) {
  t0 = std::chrono::steady_clock::now();
  if (argc < 4) fail("usage: network IN.net OUT.surf|- SIZE [--refine] [--threads N] [--inp FILE] [--dat FILE] [--openings FILE]");
  double size = atof(argv[3]);
  bool fine = false, check = false;
  const char *inp = nullptr, *dat = nullptr, *csv = nullptr, *title = "MVCAD network";
  threads = std::max(1u, std::thread::hardware_concurrency());
  for (int i = 4; i < argc; i++) {
    if (!strcmp(argv[i], "--refine")) fine = true;
    if (!strcmp(argv[i], "--spots")) check = true;
    if (!strcmp(argv[i], "--threads") && i + 1 < argc) threads = std::max(1, atoi(argv[++i]));
    if (!strcmp(argv[i], "--inp") && i + 1 < argc) inp = argv[++i];
    if (!strcmp(argv[i], "--dat") && i + 1 < argc) dat = argv[++i];
    if (!strcmp(argv[i], "--openings") && i + 1 < argc) csv = argv[++i];
    if (!strcmp(argv[i], "--title") && i + 1 < argc) title = argv[++i];
  }
  if (!(size > 0)) fail("the size must be positive");
  double L = fine ? size * 2 : size;
  load(argv[1]);
  buildJoints();
  buildGrid();
  say("%zu vessels, %zu joints, %zu grid entries, %d threads", strands.size(), rounding.size(), entries.size(), threads);
  polygonise(L);
  say("polygonised: %zu triangles", T.size() / 3);
  link();
  findFaces();
  parallel((int64_t)X.size(), 4096, [&](int64_t a, int64_t b, int) {
    for (int64_t v = a; v < b; v++) X[v] = putBack(X[v], face[v]);
  });
  for (int r = 0; r < 9; r++) {
    long long s = splitLong(L * 4 / 3), c = collapseShort(L * (r < 2 ? .6 : .8), L * 4 / 3), f = flips(4);
    relax(2, r < 6 ? .8 : .6);
    if (r % 3 == 2) compact();
    say("remesh %d: split %lld, removed %lld, flipped %lld", r + 1, s, c, f);
  }
  flips(4);
  compact();
  relax(4, .5);
  if (fine) {
    report("before refining");
    refineOnce();
    relax(2, .5);
    flips(3);
    relax(2, .5);
  }
  // With no rounding a crease is what was asked for, and on a coarse mesh smoothing would shrink thin vessels.
  if (size <= rhoMax / 6)
    if (int64_t n = polish()) say("smoothed around %lld vertices in tight crotches", (long long)n);
  report("surface");
  if (check) spots();
  auto op = openings();
  int count;
  auto piece = pieces(count);
  say("%zu openings, %d connected pieces", op.size(), count);
  if (strcmp(argv[2], "-")) save(argv[2], op, piece);
  if (inp) saveInp(inp, title, op, piece, count);
  if (dat) saveDat(dat, title);
  if (csv) saveOpenings(csv, op, piece);
  say("%s", "done");
}
