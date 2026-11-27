# SliceField: realistic 3D-print shader for Blender

[![Latest release](https://img.shields.io/github/v/release/FrederikHasecke/slicefield?label=release)](https://github.com/FrederikHasecke/slicefield/releases/latest)
[![Blender 4.2 – 5.3](https://img.shields.io/badge/Blender-4.2%20%E2%80%93%205.3-orange?logo=blender&logoColor=white)](https://www.blender.org/download/)
[![CI: Blender 4.2, 5.2, 5.3](https://github.com/FrederikHasecke/slicefield/actions/workflows/ci.yml/badge.svg)](https://github.com/FrederikHasecke/slicefield/actions/workflows/ci.yml)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

**Make any Blender mesh look 3D printed, in one click.** SliceField is a free, open-source
Blender add-on that slices your model like a real FDM print and renders layer lines, perimeters,
top infill, seams and bead relief in the shader. No UVs, no remeshing, no changes to your mesh.

**[⬇ Download the latest release](https://github.com/FrederikHasecke/slicefield/releases/latest)**
· Blender 4.2 to 5.3 · Windows, macOS, Linux

![3DBenchy in PLA under studio light, sliced with SliceField](docs/images/benchy_hero.jpg)

## Install

1. Download the zip for your platform from the
   [latest release](https://github.com/FrederikHasecke/slicefield/releases/latest).
2. In Blender: *Edit → Preferences → Get Extensions → ⌄ → Install from Disk…* and pick the zip.

Runs on Blender 4.2 or newer (tested on 4.2, 5.2 and 5.3) on Windows, macOS (Intel and Apple
Silicon) and Linux (x64 and ARM). Nothing else to install: shapely is bundled, NumPy ships with
Blender. There is no Windows-ARM build (shapely publishes no wheel for it). SliceField makes no
network connections.

The preview images and the video use the 3DBenchy by Daniel Norée and Paulo Kiefe of Creative
Tools, public domain (CC0 1.0), from [3dbenchy.com](https://www.3dbenchy.com).

## Quick start

1. **Import** your model in print orientation: +Z is the build direction.
2. **Set the units** so it has its real size: *Scene Properties → Units*, Unit Scale 0.001 and
   Length Millimeters for an STL in mm, or click *Use 1 Unit = 1 mm* in the SliceField panel.
3. **Slice:** select the objects, then *3D Viewport → Sidebar (N) → SliceField → Slice & Apply*.
   Slicing runs in short steps, so Blender stays usable (**Esc** cancels), and takes 0.3–40 s per
   part; the 226k-triangle 3DBenchy takes 30 s.
4. **Pick a filament preset** and a color.
5. **Render** in Cycles or EEVEE.

https://github.com/user-attachments/assets/f7dd9447-becc-44bb-a389-ed75017f8ed7

<details>
<summary>Preview loop, if the video does not load</summary>

![Tutorial video preview: filament presets](docs/images/benchy_preview.webp)

</details>

## Features

- **Sliced, not faked.** Layer steps follow the geometry: fine on steep walls, wide treads on
  shallow slopes, perimeters and infill on flat tops. No tiling noise texture.
- **Filament presets.** PLA, Matte PLA, Silk PLA, PETG, ABS, Translucent PETG, TPU, Carbon Fibre
  and Wood Fill, with fibre flecks, streaks and glints for the filled filaments.
- **Real slicer settings.** Layer height, line width, perimeter count, infill angle and seam
  placement.
- **Cycles and EEVEE.** A regular node material with live settings, shared across objects or
  per object.
- **Your mesh stays yours.** One click brings the original materials back.
- **Scriptable.** `apply_to(obj)` from Python, and headless slicing and rendering for batch
  renders (see [CONTRIBUTING.md](CONTRIBUTING.md#scripting-and-headless-runs)).

## Gallery

<p>
  <img src="docs/images/hero_plate.jpg" width="49%" alt="Parts on a plate: dome, cone, cylinder, stepped pyramid, two ramps">
  <img src="docs/images/hero_vases.jpg" width="49%" alt="Silk PLA and Translucent PETG vases, backlit">
</p>

Up close: steps on a dome, a cone and a 45° ramp, wide treads on a 10° ramp, flat tops with
perimeters and infill.

![Macros: dome, cone, steep ramp, shallow ramp, flat top, stepped pyramid](docs/images/details.jpg)

Filament presets, with the Carbon Fibre and Wood Fill filler at macro distance:

![Filament presets: PLA, Silk PLA, Translucent PETG, TPU, Carbon Fibre, Wood Fill](docs/images/filaments.jpg)

## Settings

Set before slicing: Model Units (the panel warns if a part would print over 2 m), Layer Height,
Resolution, Seam and Storage. **Seam** is *Rear* (back of every loop), *Aligned* (default;
follows the layer below, snaps to a sharp corner), *Random* or *None* (smooth walls, no seam
bulge). **Storage** packs the field
textures into the `.blend` (default) or writes them as EXR files next to it.

Live settings, changed at any time without slicing again:

| Panel | Settings |
|---|---|
| (main) | Filament preset |
| Filament | Color, Roughness, Subsurface, Transmission |
| Lines | Line Width, Perimeters, Top Infill Angle |
| Surface | Relief Strength, Layer Jitter, Line Jitter |
| Filler | Particles, Particle Size, Fibre Streaks, Tone Variation, Glints |

They are shared by every object using the *FDM SliceField Settings* node group; the copy icon
gives the active object its own.

The same settings are under *Properties → Material → SliceField*.

The **×** next to the slice info restores the original materials. After a geometry edit the
panel shows "Mesh changed: slice again". Slicing also adds an *FDM Phong* modifier at the end
of the stack: leave it there, the material needs it on smooth-shaded meshes.

**In your own materials:** the look is a node group per object, `FDM_SliceField_<object>`
(Shader Editor: *Add → Group*). Its outputs are the full **Shader**, **Base Color**,
**Roughness**, **Normal** (world space, for any BSDF's Normal input) and the masks **Wall**,
**Perimeter**, **Seam** and **Outline Map**. Mix the Shader with paint or wear, or run decals
through the Normal so they follow the layer lines. You can edit the SliceField material itself
or put your own material in the object's slot: slicing again rebuilds only the group and keeps
both. The fields are in the object's own coordinates, so use the group only on that object.

![The look group in user materials: as sliced, a paint band over the group's Normal, primer on the Wall mask, the Perimeter mask tinted](docs/images/own_materials.jpg)

**Export to other engines:** *SliceField → Export PBR Maps* bakes with Cycles into PNG maps
for game engines and other tools: `<object>_basecolor` (sRGB), `_roughness`, `_metallic` (only
when something is metallic) and `_normal` (tangent space, 16 bit, OpenGL as in Blender, glTF,
Unity and Godot; tick *DirectX Normal Map* for an extra `_normal_dx` for Unreal). It also makes
an `<object> PBR` material from the maps: put it in the object's slot before exporting glTF, FBX
or USD.

- **Source:** *SliceField Look* bakes the look as sliced. *Object's Materials* bakes what the
  slots show, so paint, decals or wear mixed over the look come along. Shaders without a base
  colour (Transparent, Holdout, ...) bake as black, and the operator names them.
- **UV Map:** the first bake unwraps the mesh into a *SliceField Bake* UV map (Smart UV
  Project), or pick *Active UV Map* to use your own.
- **Size:** layer lines need about three texels per layer. The 3DBenchy at 4096 px gets 0.046 mm
  texels, enough for 0.2 mm layers; the operator warns and names a size when the map is too
  coarse.
- The bake runs in a second Blender on a copy of the file, so you can look around while it
  works (the 3DBenchy at 4096 px: 20 s on the GPU); **Esc** cancels.

![The 3DBenchy as sliced in Blender (Cycles), and its exported .glb in three.js and Babylon.js](docs/images/pbr_export_product.jpg)

![A paint band mixed over the look in Blender, and the same material baked with Object's Materials in three.js and Babylon.js](docs/images/pbr_export_paint_product.jpg)

## How it works

Per pixel, the shader rebuilds the printed staircase from the print height and the surface
normal. The only data taken from the mesh is, per layer, the distance to the slice outline,
stored in a sparse texture atlas; perimeters and infill come from it. See
[docs/DESIGN.md](docs/DESIGN.md).

## Contributing

Bug reports and feature requests go to the
[issue tracker](https://github.com/FrederikHasecke/slicefield/issues), which also lists the
known limitations. To work on the code, start with [CONTRIBUTING.md](CONTRIBUTING.md). If you
render something with SliceField, a ⭐ helps others find it.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).
