# FDM SliceField

A Blender add-on that gives any mesh a realistic FDM 3D-print look: layer lines, perimeter
loops, top infill, seams and bead-level relief, computed per pixel in the shader. No UVs, no
extra attributes, no changes to your mesh.

![Parts on a plate: dome, cone, cylinder, stepped pyramid, two ramps](docs/images/hero_plate.jpg)
![Silk PLA and Translucent PETG vases, backlit](docs/images/hero_vases.jpg)

How the print surface behaves, up close: steps on a dome, a cone and a 45° ramp, wide treads on
a 10° ramp, flat tops with perimeters and infill, vertical walls.

![Macros: dome, cone, steep ramp, shallow ramp, flat top, stepped pyramid](docs/images/details.jpg)

Filament presets, with the Carbon Fibre and Wood Fill filler look up close:

![Filament presets: PLA, Silk PLA, Translucent PETG, TPU, Carbon Fibre, Wood Fill](docs/images/filaments.jpg)

Seam placement, lit (top) and in Diagnostic View (bottom, seam in yellow):

![Seam placement: Rear, Aligned, Random](docs/images/seam.jpg)

## Install

Blender 4.2 or newer. Download the zip for your platform from the releases, then
*Edit → Preferences → Get Extensions → ⌄ → Install from Disk…*. Shapely is bundled, NumPy
ships with Blender. There is no Windows-ARM build (shapely publishes no wheel for it).

## Use

1. Put meshes in print orientation (+Z = build direction, real size).
2. Select them, then in *3D Viewport → Sidebar (N) → FDM* click **Slice & Apply**.
   Slicing runs in the background; **Esc** cancels.

Set before slicing: Model Units (the panel warns if a part would print over 2 m), Layer Height,
Resolution, Seam, Storage. The field textures are packed into the `.blend` by default; *External
EXR Files* writes them next to the file instead.

The FDM material is linked to the object, so the **×** next to the slice info restores the
original materials. After a geometry edit the panel shows "Mesh changed: slice again".

**Seam:** *Rear* (back of every loop), *Aligned* (default; follows the layer below, snaps to a
sharp corner) or *Random*. Walls get a small bulge there.

**Live settings** are shared by every object using the *FDM SliceField Settings* node group;
the copy icon gives the active object its own.

| Panel | Settings |
|---|---|
| (main) | Filament preset, Diagnostic View |
| Filament | Color, Roughness, Subsurface, Transmission |
| Lines | Line Width, Perimeters, Top Infill Angle |
| Surface | Relief Strength, Layer Jitter, Line Jitter |
| Filler | Particles, Particle Size, Fibre Streaks, Tone Variation, Glints |

Diagnostic View: red = riser/wall, yellow = seam, green = perimeter on a tread, blue = atlas hit.
Smooth shading is honoured through an **FDM Phong** Geometry Nodes modifier added on slicing.

## How it works

Per pixel, the shader rebuilds the printed staircase from the frozen print height and the
surface normal. The only mesh data is, per layer, the distance to the slice outline, stored in a
sparse EXR atlas and sampled where treads exist; perimeters and infill come from it. Prep takes
0.3–40 s per part. See [docs/DESIGN.md](docs/DESIGN.md).

## Known gaps, in priority order

1. **Phong is C0:** layer lines on very coarse smooth meshes can kink slightly at triangle
   edges. The silhouette stays polygonal; add a Subdivision modifier for that.
2. **No LOD.** Cycles supersampling averages the micro-normals correctly but needs samples.
   For animation or EEVEE, fade relief by pixel footprint (camera distance × pixel angle)
   and move the lost slope variance into anisotropic roughness.
3. Bridge direction, ironing, gap-fill widths and turnaround blobs are approximations.
   For exact toolpaths, replace the slicing step with segments parsed from real slicer G-code;
   the shader stays unchanged.
4. **Seam:** each block (2.56 mm at the default resolution) stores the two seams nearest
   it, so a third seam within that distance gets no zit. Aligned does not prefer concave
   corners the way slicers do; it takes the sharpest corner.
5. Multi-part beds: each part is centred and grounded independently (min Z = 0).

## Development

`fdm_slicefield/` is the extension (`core.py`: fields and material, `__init__.py`: N-panel),
`tests/` the Blender-free pytest suite and the render regression check, `tools/` the dev
scripts. Fetch the shapely wheels once, then run the checks through `tools/check.sh`:

```bash
python3 tools/wheels.py download && python3 tools/wheels.py vendor --python 3.13
tools/check.sh            # core + in-Blender field check; `addon` adds test_addon.py
tools/check.sh render     # small Cycles + EEVEE renders vs tests/render/ref (CPU only)
```

After an intended change to the look, `tools/check.sh render --update` rewrites the references
(Blender 5.2, the version CI compares on); commit them with the change.

Scripting: `import slicefield; slicefield.apply_to(obj, h=0.2)` (with `tools/` on `sys.path`).
Headless slicing and renders: `tools/slicefield.py` and `tools/render_tests.py`, see their
docstrings. Build the zips with
`blender -b --command extension build --source-dir fdm_slicefield --output-dir dist --split-platforms`.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).
