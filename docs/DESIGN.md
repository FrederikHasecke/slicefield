# Design notes

## The model

1. **Staircase is analytic.** Only frozen print-Z and the normal are needed. For
   `a = |n_z|`, a mesh crossing a layer period of height `h` is the riser for a fraction `r = 1 - a²`
   and the tread for the rest. The shading normal is built directly: risers face horizontally along the smooth
   normal, treads face straight up/down, each tilted by its bead cross-section. No Bump
   node, so nothing is differentiated over the triangles (no facets, no EEVEE 2×2 blocks). Walls (`a=0`) are all riser
   and flats (`a=1`) all tread, with smooth terracing in between. Layer indices are
   `floor(z/h)` (riser) and `floor(z/h ∓ 0.5)` (tread). With `Z_EPS = 0.02 mm`, CAD heights
   in multiples of 0.05 mm sit ≥0.1 layer from any boundary, which avoids layer-parity
   flicker on flat CAD faces.
2. **Contours come from slicing, without stitching.** Treads need the distance to their
   layer's slice contour (perimeter bands vs skin). A nearest-segment query does not
   need connected loops, so the raw triangle/plane segments go straight into a shapely
   STRtree. Unlike contour stitching, this has no failure mode on touching or degenerate contours.
3. **Sparse per-layer atlas.** The distances are stored in 32×32 blocks at 0.08 mm, only
   where up- or down-facing triangles (`|n_z| ≥ 0.55`) can show a tread for that
   layer. An index EXR maps (layer, block) to an atlas slot. Blender holds every float
   image as RGBA float32, so slot `s` is stored in channel `s % 4` of tile `s // 4`
   (`CHANNEL_PACKED` alpha) instead of wasting three channels; the tiles form a
   near-square texture. The index stays full precision on the GPU (half floats are exact
   only up to 2048). The shader reads the index, then 4 nearest-texel
   atlas taps (manual bilinear + gradient for the perimeter direction, no mipmap seams in EEVEE),
   and falls back to the analytic slope distance `τ·h·a/√r` where no block exists.
   Bead patterns (perimeter iso-bands at Prusa spacing `w − h(1−π/4)`, 45°/135° skin
   alternating per layer) are generated per pixel from that smooth field.
4. **Variation:** per-layer wall relief (flow banding) and per-road tread relief come
   from white noise keyed on layer and road index (no smooth/fractal noise). Bed contact
   (`j=0`, facing down) is flat. Elevated undersides get deeper, rounder "bridge" roads.
5. **Seam:** every layer is sliced once more, the raw segments are joined into loops
   (endpoints rounded to 1e-5 mm, `line_merge`), and each loop gets one seam point (rear,
   aligned to the layer below, or random). A seam texture with the index's layout holds,
   per (layer, block), the offsets of the two seams nearest the block (RGBA half, channel
   packed). Risers read it with one tap at `j_riser` and tilt their normal along the wall
   by the slope of a bump `H(1 − ρ²/R²)²` (R = 0.3 mm, H = 0.04 mm × 0.5–1.5 per layer),
   and round their bead by the same weight.
6. **Filler (carbon fibre, wood):** four cheap terms, each `amount × pattern` so amount 0
   folds away in Cycles and plain filaments cost nothing. Particles: 3D Voronoi in print mm
   (cell = Particle Size), a disc per cell with a random tone; a fixed share of them glint
   (low roughness, random normal tilt). Fibre streaks: white noise keyed on (bead, line
   across the bead at 0.03 mm pitch), so it is constant along the extrusion; it tints the
   colour and roughness and tilts the bead normal. Tone variation: 3D Noise (4 mm) sampled on the bead centreline and offset per layer and
   road, so it changes only along the extrusion, never across it. This
   is a judged look, not measured: printed CF-PLA is a matte dark speckle, not a woven
   carbon pattern.
7. **Reflection guard:** a tread's normal is straight up, so on a slope its mirror ray can dip
   below the surface. Cycles then bends the normal per facet of the render mesh (zigzag
   highlights on coarse smooth meshes). The shader does the same against the smooth surface
   normal: `w = smoothstep(1 − R·n_s / 0.25)`, normal = normalize(mix(n, n_s, w)), with
   `R = 2(n·V)n − V`. It depends on the smooth normal only, so coarse and dense meshes match.
8. **Smooth shading:** the shader and the slicer both use the Phong-tessellated surface
   (shape factor 0.75; per-corner data from the *FDM Phong* Geometry Nodes modifier), so
   layer lines and outlines on low-poly smooth meshes come out round.
9. **Look group:** the whole graph lives in one shader node group per object
   (`FDM_SliceField_<object>`), which nests the shared settings group and outputs the full
   shader, base colour, roughness, the final world-space normal and the classification masks.
   The SliceField material is only that group and a Material Output. Slicing again clears and
   refills the group's nodes but keeps its output sockets, so links to it in the SliceField
   material or in user materials survive. A Shift+D copy shares the group until it is sliced
   itself; then it gets its own group and a copy of the material. Blender flattens groups at
   compile time and drops unused outputs, so the group costs nothing per pixel.

`self_check()` verifies the atlas packing and lookup against exact distances on a plate
with a hole (max error 0.017 mm at the hole corner) and the layer convention under 1e-4 mm noise.

## Earlier approaches

SliceField came out of three prototypes, tested on the 12 printed parts of the SO-101 robot arm:

- **Geometry:** re-implement a slicer, sweep capped beads along the stitched contours, then
  bake them into normal maps. Proximity-welded contour stitching rejected 9/12 parts, the
  sweeps were 3.7–13.9 M faces (4.9–14.8 GiB), and the bake kept the sweep's join artifacts.
- **Per-vertex shader:** store boundary distance, road tangent and roles **per vertex** on a
  0.65 mm tessellation and interpolate them across triangles. Beads are 0.44 mm, so the
  field is undersampled by construction, which shows as triangular mottling. Filtering cannot
  fix a field stored at the wrong resolution.
- **Slice field (this project):** see above.

| | Geometry | Per-vertex shader | **SliceField** |
|---|---|---|---|
| SO-101 parts accepted | 3 / 12 | 12 / 12 (mottled) | **12 / 12** |
| Prep per part | 6–14 s + 4.9–14.8 GiB | seconds | 0.3–40 s, ≤ 20 M field texels (RGBA-packed) |
| Mesh changed | baked copy, UVs | dense copy + attributes | **none** |
| Slopes/terraces | stepped geometry | normal threshold 0.92 | exact riser/tread + contour loops |

## Fluid simulation: assessment

Do not run it over whole parts. Use a geometric equivalent and keep a cropped version optional.

- **Physics:** PLA melt is about 10²–10³ Pa·s and σ ≈ 0.035 N/m. For a 0.2 mm bead the
  capillary relaxation time μL/σ is about 1–2 s, but the bead freezes in about 0.1–0.5 s.
  Surface tension therefore only slightly rounds the corners. The cross-section is set by
  nozzle squish (a stadium shape, which slicers already assume). One or two "high-viscosity
  steps" are, in practice, a small smoothing of the union of beads.
- **Cost:** about 10 cells per layer means about 0.02 mm voxels. A ~100 mm part's bounding
  box is then about 3·10¹⁰ cells. Even a narrow band around its surface is about 10⁹ voxels, so
  whole-part simulation is ruled out.
- **Equivalent at a fraction of the cost:** build an SDF from capsules along G-code
  segments, smooth-union them (fusion), and apply a few mean-curvature-flow iterations,
  which is the small-step limit of surface-tension relaxation. Mesh the result only inside a
  ~10 mm crop box. That is a few million voxels: viable for hero macro shots and as
  ground truth to calibrate the bead constants (`WALL_BEAD`, `TOP_BEAD`: depth, exponent).
  Blender 5's volume-grid SDF nodes may cover this natively (unverified).
