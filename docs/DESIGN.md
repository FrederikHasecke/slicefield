# Design notes

SliceField is a node setup: the *SliceField* Geometry Nodes modifier prepares the mesh, the
*SliceField Look* shader group renders it. `slicefield/` builds both with Python inside Blender
and saves them as `SliceField.blend`; nothing of that Python runs for users.

## The model

1. **Staircase is analytic.** Only the height and the normal are needed. For
   `a = |n_z|`, a mesh crossing a layer period of height `h` is the riser for a fraction `r = 1 - a²`
   and the tread for the rest. The shading normal is built directly: risers face horizontally along the smooth
   normal, treads face straight up/down, each tilted by its bead cross-section. The normal is
   computed, not bumped, so nothing is differentiated over the triangles. Walls (`a=0`) are all riser
   and flats (`a=1`) all tread, with smooth terracing in between. Layer indices are
   `floor(z/h)` (riser) and `floor(z/h ∓ 0.5)` (tread). With `Z_EPS = 0.02 mm`, CAD heights
   in multiples of 0.05 mm sit ≥0.1 layer from any boundary, which avoids layer-parity
   flicker on flat CAD faces.
2. **Print frame and units.** The part is sliced in its own frame: object space, stretched by
   the object's scale per axis (the lengths of the object-to-world matrix's columns, so a point
   maps as `K p` and a normal as `n / K`). The build direction is local +Z and the bed the
   part's lowest point, which the modifier stores in the z of `sf_center`. A part prints as its
   mesh lies, and the layers move with it however the object or its parents move. Exact for
   any object transform; under a parent that is rotated against a non-uniformly scaled child
   (shear) the layer height is approximate. Deforming meshes (armature, shape keys) are sliced
   as they are deformed, so their layers move over the surface; holding them would take the
   rest position and normal per pixel. The look's final normal goes back to world space for
   the BSDF.
   The modifier reads neither the object's transform nor a driver, so it depends on the mesh
   alone and moving or animating the object never re-runs it: any driver on its node group,
   even one to a constant scene property, re-runs it on every frame. Applying it bakes the same
   object-space data into the mesh, so an applied part keeps its look.
   Millimetres per scene unit come from the modifier's *Model Units* menu: a fixed unit, the
   scene's unit scale, or *Auto* (default), which takes the scene's unit scale unless it is
   still 1.0 and the part (its size times the object's scale) is larger than 1 unit; then the
   mesh is in mm (a default STL import, which would otherwise be a 60 m boat). The scene's
   unit scale comes from a driver on a Value node in the look group: a Context Property
   variable (*Active Scene*) in an *Averaged Value* driver, so no Python runs and the driver
   still works after the asset is appended into another file. The modifier stores what it
   knows without the scene and the transform in `sf_flat` (`1 + m` on flat faces, `−m`
   elsewhere, as EEVEE allows the material no further mesh attribute): `m` = mm per unit for a
   fixed unit, 0 for Scene Units, and for Auto 10⁶ plus the part's extent on each axis in
   object units (7 bits each, in quarter octaves). The look group resolves 0 and Auto with its
   driver and the object's scale on each axis; an older modifier's 1/0 in `sf_flat` reads as 0.
   The rounding moves Auto's 1-unit bound by up to 9 %: a part 1 to 1.09 units in size can go
   either way, depending on how its size splits between mesh and object scale, so applying
   the scale can switch it between mm and metres. Accepted: such a part is a 1 mm or a 1 m
   part, neither of them a print in an untouched scene. The segment search runs in scene units and
   converts only the nearest distance, so the per-object value costs few nodes.
3. **Outlines of flat tops come from the modifier.** A tread needs the distance to its layer's
   outline (perimeter bands vs infill). On a flat face (`|n_z| > 0.99999`) that outline is the
   face's own convex edges: the modifier takes the edges of flat faces that turn convex by more
   than 8° (or are open), so the foot of a boss on a top face, a concave edge, is not one, as in
   a slicer. It splits each flat triangle 4^k ways, k from its longest edge, until edges are
   below 3 mm. The modifier knows neither the scene's units nor the object's scale (see 2), so it
   takes object units as the fixed Model Units, else as millimetres for a part over 1 unit
   and as metres otherwise, and keeps the split between 1/8 and 1/64 of the
   part's size, so a wrong guess (an unapplied object scale, a cm or inch scene) costs or
   loses little. It stores on every flat face the outline edges nearest its centre and its three
   corners (four segments, 8 face attributes). The nearest-edge search stretches Z by 10⁴, so
   only outlines of the face's own height compete. The shader takes the nearest of the four in
   XY per pixel and ignores a segment more than h/2 above or below the pixel's unsmoothed
   height (Phong lowers smooth-shaded rims). The modifier marks the outline edges sharp:
   splitting adds rim vertices that only the flat side has, and on a smooth-shaded mesh their
   normals would alternate with the shared ones (a sawtooth along the rim). Against an exact
   slice of a plate with a hole and a boss, perimeter and infill fall on the same side on 99.9 %
   of the flat area (`tests/test_library.py`). On other parts (`tests/test_models.py`) the
   four segments miss the nearest outline edge on more of the long thin triangles of an n-gon
   cap: 99.6-99.9 % on cylinder and cone caps and ramp tops. Below a flat top that meets a
   slope a slicer cuts the slope at the layer's mid-plane, so its outline lies
   `(z − plane) / tan(slope)` further out than the face's edge (98.0-98.9 % agreement on 10°
   and 45° ramps). Zero-height faces between a flat face and its side hide the convex rim
   (97.6 % on a hemisphere bisected along an edge ring). The search runs in object space, so
   under a non-uniform object scale the edge nearest in the print frame can be missing: with
   the plate stretched in Y by its object scale, 99.95 % agree at 1.25×, 99.82 % at 2×, 99.71 %
   at 4× and 99.29 % at 10×. Accepted: reading the scale would re-run the modifier on every
   move. Unwelded triangles (an STL imported without merging) leave every edge open, so a part
   with open edges is welded first; its open edges are marked sharp before, so it shades as
   before.
4. **Slopes use the slope.** Off flat faces the tread is a band between two risers, `h·a/√r`
   wide, and the distance to its outline is `τ·h·a/√r` (τ: position across the band). This is
   exact on a straight slope; on near-flat curved tops, where the band is wide and the slope
   changes across it, the infill can show oval patches in close-ups.
   Bead patterns (perimeter iso-bands at Prusa spacing `w − h(1−π/4)`, 45°/135° infill
   alternating per layer) are generated per pixel from that distance.
5. **Variation:** per-layer wall relief (flow banding) and per-road tread relief come
   from white noise keyed on layer and road index. Bed contact
   (`j=0`, facing down) is flat. Elevated undersides get deeper, rounder "bridge" roads.
6. **Seam:** the modifier stores the part's bounding-box centre (x, y); the seam of each layer sits
   where the wall crosses the ray from there at angle φ (+Y, the back; or a white-noise angle
   per layer with Random Seam) and faces along it, so the ray leaving a loop marks one seam per
   loop it crosses. A loop the ray misses gets none. Walls within R of the seam tilt their
   normal along the wall by the slope of a bump `H(1 − ρ²/R²)²` (R = 0.3 mm, H = 0.04 mm ×
   0.5–1.5 per layer, × Seam) and round their bead by the same weight.
7. **Filler (carbon fibre, wood):** four cheap terms, each `amount × pattern` so amount 0
   folds away in Cycles and plain filaments cost nothing. Particles: 3D Voronoi in print mm
   (cell = Particle Size), a disc per cell with a random tone; a fixed share of them glint
   (low roughness, random normal tilt). Fibre streaks: white noise keyed on (bead, line
   across the bead at 0.03 mm pitch), so it is constant along the extrusion; it tints the
   colour and roughness and tilts the bead normal. Tone variation: 3D Noise (4 mm) sampled on the bead centreline and offset per layer and
   road, so it changes only along the extrusion, never across it.
8. **Reflection guard:** a tread's normal is straight up, so on a slope its mirror ray can dip
   below the surface. Cycles then bends the normal per facet of the render mesh (zigzag
   highlights on coarse smooth meshes). The shader does the same against the smooth surface
   normal: `w = smoothstep(1 − R·n_s / 0.25)`, normal = normalize(mix(n, n_s, w)), with
   `R = 2(n·V)n − V`. It depends on the smooth normal only, so coarse and dense meshes match.
9. **Smooth shading:** the shader uses the Phong-tessellated surface (shape factor 0.75;
   per-corner `n nᵀ` and `(p·n) n` stored by the modifier on the final mesh, so Bevel or
   Subdivision above it count), so layer lines on low-poly smooth meshes
   come out round. The modifier builds the corner normals from smooth fans and sharp edges, as
   Blender shades them without custom normals: its Normal node gives face normals on corners
   in a file from before 4.4, and the release is built on 4.2. Custom normals (Weighted
   Normal) do not count. Phong tessellation is only C0, so on very coarse meshes layer lines can kink
   slightly at triangle edges, and the silhouette stays polygonal.
   On shallow slopes both fade to the facet: from a 25° slope (of the smooth normal) down to 5°
   the Phong offset goes to zero and the normal that sets the staircase (riser share, wall
   direction, tread width) goes to the true face normal, by a smoothstep in sin(slope). A
   height error `e` moves a step by `e / tan(slope)` across the surface, ten times `e` at 6°,
   and on CAD meshes the smooth normals of long sliver faces lean towards a filleted edge
   (Phong offsets up to half a layer on the 3DBenchy's roof), which bent the steps there. The
   facets of a CAD mesh lie on the surface, so their steps come out straight. On shallow tops
   of low-poly smooth meshes (a UV sphere's polar cap) the steps follow the facets instead of
   the round surface, as a slicer slicing that mesh would.
10. **Look group and materials:** the whole graph is one shader group, *SliceField Look*, with
   the settings as inputs in panels and the full shader, base colour, roughness, the final
   world-space normal and the classification masks as outputs. Each filament material is that
   group with the preset's values and a Material Output; the modifier assigns the material
   picked in its Material field. Blender flattens groups at compile time and drops unused
   outputs, so the group costs nothing per pixel.

## The asset library

`tools/build_library.py` builds `SliceField.blend` (the modifier and the filament materials
marked as CC0 assets, with catalogs and the thumbnails in `library/previews/`). A release builds
it with Blender 4.2, the oldest supported, since a file saved by a newer Blender does not open
in an older one. `tools/publish_library.py` adds the listing Blender 5.2+ reads from a static
web server (`blender -c asset_listing generate`); CI publishes it on GitHub Pages, and the
asset-library extension in `extension/` (Blender 5.3+) points Blender at it.
