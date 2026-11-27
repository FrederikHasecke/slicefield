# Design notes

## The model

1. **Staircase is analytic.** Only frozen print-Z and the normal are needed. For
   `a = |n_z|`, a mesh crossing a layer period of height `h` is the riser for a fraction `r = 1 - a²`
   and the tread for the rest. The shading normal is built directly: risers face horizontally along the smooth
   normal, treads face straight up/down, each tilted by its bead cross-section. The normal is
   computed, not bumped, so nothing is differentiated over the triangles. Walls (`a=0`) are all riser
   and flats (`a=1`) all tread, with smooth terracing in between. Layer indices are
   `floor(z/h)` (riser) and `floor(z/h ∓ 0.5)` (tread). With `Z_EPS = 0.02 mm`, CAD heights
   in multiples of 0.05 mm sit ≥0.1 layer from any boundary, which avoids layer-parity
   flicker on flat CAD faces.
2. **Contours come from slicing, without stitching.** Treads need the distance to their
   layer's slice contour (perimeter bands vs skin). A nearest-segment query does not
   need connected loops, so the raw triangle/plane segments go straight into a shapely
   STRtree, which also handles touching or degenerate contours.
3. **Sparse per-layer atlas.** The distances are stored in 32×32 blocks at 0.08 mm, only
   where up- or down-facing triangles (`|n_z| ≥ 0.55`) can show a tread for that
   layer. An index EXR maps (layer, block) to an atlas slot. Blender holds every float
   image as RGBA float32, so slot `s` is stored in channel `s % 4` of tile `s // 4`
   (`CHANNEL_PACKED` alpha); the tiles form a
   near-square texture. The index stays full precision on the GPU (half floats are exact
   only up to 2048). The shader reads the index, then 4 nearest-texel
   atlas taps (manual bilinear + gradient for the perimeter direction),
   and falls back to the analytic slope distance `τ·h·a/√r` where no block exists.
   Bead patterns (perimeter iso-bands at Prusa spacing `w − h(1−π/4)`, 45°/135° skin
   alternating per layer) are generated per pixel from that smooth field.
4. **Variation:** per-layer wall relief (flow banding) and per-road tread relief come
   from white noise keyed on layer and road index. Bed contact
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
   road, so it changes only along the extrusion, never across it.
7. **Reflection guard:** a tread's normal is straight up, so on a slope its mirror ray can dip
   below the surface. Cycles then bends the normal per facet of the render mesh (zigzag
   highlights on coarse smooth meshes). The shader does the same against the smooth surface
   normal: `w = smoothstep(1 − R·n_s / 0.25)`, normal = normalize(mix(n, n_s, w)), with
   `R = 2(n·V)n − V`. It depends on the smooth normal only, so coarse and dense meshes match.
8. **Smooth shading:** the shader and the slicer both use the Phong-tessellated surface
   (shape factor 0.75; per-corner data from the *FDM Phong* Geometry Nodes modifier), so
   layer lines and outlines on low-poly smooth meshes come out round. Phong tessellation is
   only C0, so on very coarse meshes layer lines can kink slightly at triangle edges, and the
   silhouette stays polygonal.
9. **Look group:** the whole graph lives in one shader node group per object
   (`FDM_SliceField_<object>`), which nests the shared settings group and outputs the full
   shader, base colour, roughness, the final world-space normal and the classification masks.
   The SliceField material is only that group and a Material Output. Slicing again clears and
   refills the group's nodes but keeps its output sockets, so links to it in the SliceField
   material or in user materials survive. A Shift+D copy shares the group until it is sliced
   itself; then it gets its own group and a copy of the material. Blender flattens groups at
   compile time and drops unused outputs, so the group costs nothing per pixel.
10. **PBR bake:** Cycles has no base-colour pass, and its roughness pass counts the diffuse
   closure as roughness 1. So colour, roughness and metallic are EMIT bakes of temporary copies
   of the materials in which every BSDF (also inside node groups) is an Emission of that
   property; Mix Shader factors stay, so a mix bakes as the same mix. *SliceField Look* bakes a
   temporary material that shows only the look group. The normal is the NORMAL pass
   (tangent space) of the materials as they are. The maps go to float images and are written
   as 8-bit sRGB, 8-bit and 16-bit PNGs. The bake views each texel from above the surface, so
   the reflection guard sees `V = n_s`; that normal matched renders of the look better than the
   unguarded one (sphere macro, mean abs difference 0.032 vs 0.085). The UV map is Smart UV
   Project with one bake margin (16 px) between islands; a tighter repack (`pack_islands`,
   concave) costs 2–20 s for at most 17 % finer texels, so it is left out. The add-on bakes in
   a second Blender on a saved copy of the file (`bake.BakeJob`, with this session's Cycles
   devices), so the UI stays responsive and Esc only has to stop that process; the 3DBenchy at
   4096 px takes 19.7 s that way against 18.0 s in the same Blender.

11. **No Python threads.** Blender supports them only while its main thread waits for them,
   so slicing runs on the main thread in short steps. `core.fields_steps` is `build_fields` as a
   generator that yields per layer while marking blocks, after every 4 blocks of a layer
   (`FIELD_CHUNK`) and after every seam layer; the modal operator's 10 ms timer runs steps for
   20 ms per tick and hands control back to Blender in between, redrawing only the sidebar's
   progress bar. On the 3DBenchy (225,706 triangles, unit scale 0.001, 2 threads) a step takes
   at most 31 ms; only the mesh read (0.49 s) blocks longer, as it did with the former worker
   thread. Slice & Apply takes 29.0 s against 28.0 s with that thread, and a wheel zoom during
   slicing shows after 48 ms (p50, max 77 ms; 2 ms with the thread). The bake worker Blender
   writes its progress to a log file in its temp folder, which the bake operator's timer reads,
   instead of a pipe with a reader thread. A `multiprocessing` worker would copy the triangles
   in and the atlas (up to 1 GB) out, so it is not used.

`self_check()` verifies the atlas packing and lookup against exact distances on a plate
with a hole (max error 0.017 mm at the hole corner) and the layer convention under 1e-4 mm noise.
