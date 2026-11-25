# SliceField: realistic 3D-print shader for Blender

[![Latest release](https://img.shields.io/github/v/release/FrederikHasecke/slicefield?label=release)](https://github.com/FrederikHasecke/slicefield/releases/latest)
[![Blender 4.2+](https://img.shields.io/badge/Blender-4.2%2B-orange?logo=blender&logoColor=white)](https://www.blender.org/)
[![CI](https://github.com/FrederikHasecke/slicefield/actions/workflows/ci.yml/badge.svg)](https://github.com/FrederikHasecke/slicefield/actions/workflows/ci.yml)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

**Make any Blender mesh look 3D printed, in one click.** SliceField is a free, open-source
Blender add-on that turns a model into a convincing FDM print: layer lines, perimeter loops,
top infill, seams and bead-level relief, computed per pixel in the shader. No UVs, no extra
attributes, no remeshing, no changes to your mesh.

![Parts on a plate: dome, cone, cylinder, stepped pyramid, two ramps](docs/images/hero_plate.jpg)

Made for artists and makers: product shots of printed parts, model listings, maker videos and
explainers. It also holds up in the close-ups where a smooth CAD render gives itself away:
rapid-prototype reviews, design visualization, and robotics and simulation scenes, like a
gripper camera looking at a printed fixture from a few centimetres away.

- **Sliced, not faked.** Each part is sliced like a real print. Layer steps follow the
  geometry: fine on steep walls, wide treads on shallow slopes, perimeters and infill on flat
  tops. No tiling noise texture.
- **One click.** Select, *Slice & Apply*, render. Slicing runs in the background; prep takes
  0.3–40 s per part.
- **Filament presets.** PLA, Silk PLA, Translucent PETG, TPU, Carbon Fibre and Wood Fill, with
  fibre flecks, streaks and glints for the filled filaments.
- **Real slicer settings.** Layer height, line width, perimeter count, infill angle and seam
  placement (Rear, Aligned, Random).
- **Cycles and EEVEE.** A regular node material with live settings, shared across objects or
  per object, plus a Diagnostic View that shows what the shader sees.
- **Your mesh stays yours.** The original materials come back with one click.
- **Scriptable.** `apply_to(obj)` from Python and headless slicing and rendering, for batch
  renders and pipelines.

![Silk PLA and Translucent PETG vases, backlit](docs/images/hero_vases.jpg)

## Gallery

How the print surface behaves, up close: steps on a dome, a cone and a 45° ramp, wide treads on
a 10° ramp, flat tops with perimeters and infill, vertical walls.

![Macros: dome, cone, steep ramp, shallow ramp, flat top, stepped pyramid](docs/images/details.jpg)

Filament presets, with the Carbon Fibre and Wood Fill filler look up close:

![Filament presets: PLA, Silk PLA, Translucent PETG, TPU, Carbon Fibre, Wood Fill](docs/images/filaments.jpg)

Seam placement, lit (top) and in Diagnostic View (bottom, seam in yellow):

![Seam placement: Rear, Aligned, Random](docs/images/seam.jpg)

## Tutorial: slicing the 3DBenchy

![3DBenchy in PLA under studio light, sliced with SliceField](docs/images/benchy_hero.jpg)

The steps from STL to a printed look, in Cycles on the GPU with an HDRI:

1. **Import** the STL (*File → Import → STL*, scale 1).
2. **Units:** *Scene Properties → Units*: Unit Scale 0.001, Length Millimeters, so the boat is
   60 × 31 × 48 mm. (Or click *Use 1 Unit = 1 mm* in the SliceField panel.)
3. **Slice & Apply** in the SliceField panel: 0.2 mm layers; 30 s for this 243k-triangle model.
4. **Pick a filament preset** and a color.
5. **Light it:** an HDRI in the World, Cycles with *Device: GPU Compute*, denoising on.

![The filament presets on the Benchy](docs/images/benchy_filaments.jpg)

![Benchy hull and cabin at macro distance: layer steps, beads and the seam](docs/images/benchy_macro.jpg)

https://github.com/user-attachments/assets/e3fa7519-f6c7-42f4-9ab0-2214bb6a9ef8

<details>
<summary>Preview loop, if the video does not load</summary>

![Tutorial video preview: filament presets](docs/images/benchy_preview.webp)

</details>

The scene and frames come from `tools/benchy_demo.py` (1920×1080, 128 samples, denoised, 1.5 h on one RTX 3080 Ti for
the 780 frames, plus 30 s of slicing);
`tools/benchy_video.py` adds the captions and encodes the video. Download the
[3DBenchy](https://www.3dbenchy.com) (CC0, by Creative Tools) and CC0 HDRIs from
[Poly Haven](https://polyhaven.com/hdris) (`studio.exr`, `sunrise.exr`, `city.exr`,
`courtyard.exr` in one folder), then:

```bash
tools/check.sh run blender -b --factory-startup --python tools/benchy_demo.py -- \
    --stl 3DBenchy.stl --hdri-dir path/to/hdris --shot all --res 1920 --samples 128 --denoise
python3 tools/benchy_video.py
```

## Install

Blender 4.2 or newer on Windows, macOS (Intel and Apple Silicon) or Linux (x64 and ARM).
Download the zip for your platform from the
[latest release](https://github.com/FrederikHasecke/slicefield/releases/latest), then
*Edit → Preferences → Get Extensions → ⌄ → Install from Disk…*. Shapely is bundled, NumPy
ships with Blender. There is no Windows-ARM build (shapely publishes no wheel for it).

## Use

1. Put meshes in print orientation (+Z = build direction, real size).
2. Select them, then in *3D Viewport → Sidebar (N) → SliceField* click **Slice & Apply**.
   Slicing runs in the background; **Esc** cancels.

Set before slicing: Model Units (the panel warns if a part would print over 2 m), Layer Height,
Resolution, Seam, Storage. The field textures are packed into the `.blend` by default; *External
EXR Files* writes them next to the file instead.

The SliceField material is linked to the object, so the **×** next to the slice info restores the
original materials. After a geometry edit the panel shows "Mesh changed: slice again".

**Seam:** *Rear* (back of every loop), *Aligned* (default; follows the layer below, snaps to a
sharp corner), *Random* or *None*. Walls get a small bulge at the seam; *None* leaves them smooth.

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

The same settings are under *Properties → Material → SliceField*.

**In your own materials:** the look is a node group per object, *FDM_SliceField_<object>*
(Shader Editor: *Add → Group*). Its outputs are the full **Shader**, **Base Color**,
**Roughness**, **Normal** (world space, for any BSDF's Normal input) and the masks **Wall**,
**Perimeter**, **Seam** and **Outline Map**. Mix the Shader with paint or wear, or run decals
through the Normal so they follow the layer lines. You can edit the SliceField material itself
or put your own material in the object's slot: slicing again rebuilds only the group and keeps
both. The fields are in the object's own coordinates, so use the group only on that object.

**FDM Phong modifier:** slicing adds a Geometry Nodes modifier named *FDM Phong*, pinned last
in the stack. Leave it there: at render time the material reads the corner normals it stores
to round off coarse smooth-shaded meshes, matching the rounded surface the slice was cut from.
Without it, layer lines and outlines on those meshes come out faceted. It reads the final mesh,
so modifiers above it (Bevel, Subdivision, Weighted Normal) still count. On flat-shaded meshes
it has no effect. The **×** next to the slice info removes it with the material.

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

## Contributing

Bug reports and feature requests are welcome in the
[issue tracker](https://github.com/FrederikHasecke/slicefield/issues); the known gaps above are
the best place to start. If you render something with it, a ⭐ helps others find the add-on.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).
