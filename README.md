# FDM SliceField

A Blender add-on that gives any mesh a realistic FDM 3D-print look: layer lines, perimeter
loops, alternating top/bottom infill and per-layer flow banding, computed per pixel in the
shader. It needs no UVs, no per-vertex attributes and no changes to your mesh. Low-poly,
high-poly (1M-triangle Suzanne) and real CAD parts all work.

![SO-101 part, product shot](docs/images/so101_008_product.jpg)
![Macro: perimeters, top infill, terraces](docs/images/so101_008_macro.jpg)

More renders: [docs/images/gallery.jpg](docs/images/gallery.jpg).

Filament presets on one print, and the Carbon Fibre and Wood Fill filler look up close
(Silk, Translucent PETG and TPU colours are set by hand; only Carbon Fibre and Wood Fill
presets change Color):

![Filament presets: PLA, Silk PLA, Translucent PETG, TPU, Carbon Fibre, Wood Fill](docs/images/filaments.jpg)

Seam placement (macro on top, Diagnostic View below with the seam in yellow):

![Seam placement: Rear, Aligned, Random](docs/images/seam.jpg)

## Install

Blender 4.2 or newer. Download the zip for your platform from the releases
(windows-x64, linux-x64/arm64, macos-arm64/x64), then
*Edit → Preferences → Get Extensions → ⌄ → Install from Disk…*.
The zip bundles shapely; numpy ships with Blender. There is no Windows-ARM build
(shapely publishes no wheel for it).

## Use

1. Put meshes in print orientation (+Z = build direction, real size).
2. Select them, then in *3D Viewport → Sidebar (N) → FDM* click **Slice & Apply**.
   Slicing runs in the background with progress in the panel and status bar; you can still
   orbit the view, and **Esc** cancels (objects already sliced stay sliced).

The field textures are packed into the `.blend` by default, so the file can be shared or
sent to a render farm as is. Set *Storage* to *External EXR Files* to write them to
`//slicefield_fields/<blend>_<object>_{atlas,index}.exr` instead (smaller `.blend`; save the
file first).

Slicing does not touch the mesh's own materials: the FDM material is linked to the *object*
in every material slot, so linked duplicates (Alt+D) each get their own print orientation, and
the **×** next to the object's slice info (*Remove FDM Material*) brings the original materials
back. Moving or rotating afterwards is
fine: the pattern is frozen to the object. After a geometry or modifier edit the panel shows
"Mesh changed: slice again" (mesh-hash check, about 1 s after edits stop).

**Set before slicing:** Model Units (*Scene Units*, or *1 Unit = 1 mm* for STLs imported at
scale 1; the panel warns when a part would print over 2 m and offers a button to switch), Layer Height, Resolution,
Seam, Storage.

**Seam:** where each layer's loops start and end, with a small bulge (zit) on the wall there.
*Rear* puts it at the back (+Y) of every loop, *Aligned* (default) lines it up from layer to
layer in a sharp corner where the loop has one (else it starts at the rear), *Random* moves it
on every layer.

**Live settings** live in a shared node group, *FDM SliceField Settings*, so an edit updates
every object using it. The copy icon gives the active object its own copy:

| Panel | Settings |
|---|---|
| (main) | Filament preset (PLA, Matte/Silk PLA, PETG, ABS, Carbon Fibre, Translucent PETG, Wood Fill, TPU), Diagnostic View (on/off) |
| Filament | Color, Roughness, Subsurface |
| Lines | Line Width, Perimeters, Top Infill Angle (alternates +90° per layer) |
| Surface | Relief Strength, Layer Jitter, Line Jitter |
| Filler | Particles, Particle Size (mm), Fibre Streaks, Tone Variation (along each bead), Glints (carbon fibre, wood fill) |

Diagnostic View colours: red = riser/wall, yellow = seam, green = perimeter on a tread, blue = atlas hit.

Smooth shading is honoured: slicing appends an **FDM Phong** Geometry Nodes modifier (last in
the stack) that stores per-corner normal data, so layer lines on low-poly smooth meshes come
out round. Flat-shaded faces are unaffected.

## How it works

Per pixel, the shader rebuilds the printed staircase analytically from the frozen print height
and the surface normal: on a slope, part of every layer is a vertical riser and the rest a
horizontal tread. The only mesh-derived data is, for each layer, the distance to that layer's
slice outline. It is sampled only where treads exist and stored in a sparse EXR texture atlas.
Perimeter loops and infill roads are generated from that distance field. Prep takes 0.3–40 s
per part. See [docs/DESIGN.md](docs/DESIGN.md) for the model, the earlier approaches it
replaced, and an assessment of fluid simulation.

## Known gaps, in priority order

1. **Bottom unverified:** bed-contact and bridge bead constants (`BED_BEAD`, `BRIDGE_BEAD`)
   have not been judged in a render that shows the bottom.
2. **Phong is C0:** layer lines on very coarse smooth meshes can kink slightly at triangle
   edges. The silhouette stays polygonal; add a Subdivision modifier for that.
3. **No LOD.** Cycles supersampling averages the micro-normals correctly but needs samples.
   For animation or EEVEE, fade relief by pixel footprint (camera distance × pixel angle)
   and move the lost slope variance into anisotropic roughness.
4. Bridge direction, ironing, gap-fill widths and turnaround blobs are approximations.
   For exact toolpaths, replace the slicing step with segments parsed from real slicer G-code
   (PrusaSlicer/Orca `;TYPE:` roles, Arachne widths, seams, bridges). The atlas would then
   store distance to the nearest *toolpath centreline*, and the shader stays unchanged.
5. **Seam:** each block (2.56 mm at the default resolution) stores the two seams nearest
   it, so a third seam within that distance gets no zit. Aligned does not prefer concave
   corners the way slicers do; it takes the sharpest corner.
6. Multi-part beds: each part is centred and grounded independently (min Z = 0).

## Development

```
fdm_slicefield/     the extension: core.py (fields + material), __init__.py (N-panel)
tests/              pytest suite for the field maths (no Blender needed)
test_addon.py       end-to-end add-on test (builds its own scene)
tools/              dev scripts:
  slicefield.py       headless / Python-console entry
  render_tests.py     product + macro renders of every mesh in a scene
  gallery.py          contact sheet of renders (needs Pillow)
  wheels.py           fetch shapely wheels, sync the manifest, vendor for dev
docs/               design notes and README images
```

The bundled wheels are not committed. Fetch them once (needs pip; cp311 = Blender 4.2–4.5,
cp313 = 5.x), then unpack this machine's wheel into `.vendor/` so the scripts can import shapely
outside the installed extension:

```bash
python3 tools/wheels.py download
```

```bash
python3 tools/wheels.py vendor --python 3.13
```

Checks. The field maths in `core.py` (`build_fields`, `lookup`, `phong_points`, ...) is tested
without Blender; it needs numpy, shapely and pytest:

```bash
pip install numpy shapely pytest && pytest
```

Then, in Blender, the same maths via `--check`, and operators / shared settings / re-slice /
staleness:

```bash
blender -b --factory-startup --python-exit-code 1 --python tools/slicefield.py -- --check
```

```bash
blender -b --factory-startup --python-exit-code 1 --python test_addon.py
```

Build the per-platform zips into `dist/`:

```bash
mkdir -p dist && blender -b --command extension build --source-dir fdm_slicefield --output-dir dist --split-platforms
```

Scripting: `import slicefield; slicefield.apply_to(obj, h=0.2)` (with `tools/` on `sys.path`). Headless:
`blender -b file.blend --python tools/slicefield.py -- --objects A,B [--layer 0.16] [--mm] [--seam rear|aligned|random] --save out.blend`.
Renders: `blender -b scene.blend --python tools/render_tests.py -- [--objects A,B] [--samples 64] [--res 900]
[--macro "0.5,0.5;0.4,0.65"] [--diagnostic] [--out DIR]` (the scene is never saved), then
`python3 tools/gallery.py sheet.png "out/renders/Suzanne_*.png"`.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).
