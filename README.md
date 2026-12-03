# SliceField: realistic 3D-print look for Blender

[![Latest release](https://img.shields.io/github/v/release/FrederikHasecke/slicefield?label=release)](https://github.com/FrederikHasecke/slicefield/releases/latest)
[![Blender 4.2 – 5.3](https://img.shields.io/badge/Blender-4.2%20%E2%80%93%205.3-orange?logo=blender&logoColor=white)](https://www.blender.org/download/)
[![CI: Blender 4.2, 5.2, 5.3](https://github.com/FrederikHasecke/slicefield/actions/workflows/ci.yml/badge.svg)](https://github.com/FrederikHasecke/slicefield/actions/workflows/ci.yml)
[![Assets: CC0](https://img.shields.io/badge/assets-CC0-blue)](library/LICENSE)

**Make any Blender mesh look 3D printed.** SliceField is a free asset: one Geometry Nodes
modifier and a set of filament materials. Drop it on a mesh and it renders layer lines,
perimeters and infill on flat tops, seams and bead relief. It is all nodes: no add-on to
install, no Python, nothing to bake, and a file that uses it renders anywhere, render farms
included.

![3DBenchy in PLA under studio light, with SliceField](docs/images/benchy_hero.jpg)

## Get it

- **Blender 5.3 or newer:** download `slicefield-<version>.zip` from the
  [latest release](https://github.com/FrederikHasecke/slicefield/releases/latest) and drag it
  into Blender. It is an asset-library extension: it adds the SliceField online library to
  *Preferences → File Paths → Asset Libraries*, and nothing else.
- **Blender 5.2:** add a remote asset library in *Preferences → File Paths → Asset Libraries*
  with the URL `https://frederikhasecke.github.io/slicefield/library/`.
- **Blender 4.2 to 5.1:** download `SliceField.blend` from the
  [latest release](https://github.com/FrederikHasecke/slicefield/releases/latest) and
  *File → Append* it (*NodeTree → SliceField*); the file is self-contained. To use it as an
  asset library, put it in a folder together with `blender_assets.cats.txt` from the same
  release (the catalogs) and add that folder in *Preferences → File Paths → Asset Libraries*.

The previews and the video use the 3DBenchy by Daniel Norée and Paulo Kiefe of Creative Tools, public domain
(CC0 1.0), from [3dbenchy.com](https://www.3dbenchy.com).

## Quick start

1. **Place** the model on the bed: world Z = 0 is the bed and +Z the build direction.
2. **Set the units** so it has its real size: *Scene Properties → Units*, Unit Scale 0.001 and
   Length Millimeters for an STL in mm.
3. **Drag *SliceField*** from the Asset Browser onto the object, or *Add Modifier → SliceField*.
4. **Pick a filament** in the modifier's *Material* field, and set its colour in *Material
   Properties*.
5. **Render** in Cycles or EEVEE.

![From a plain mesh to a printed 3DBenchy: drop SliceField on it, then swap filament materials in the modifier](docs/images/slicefield_preview.webp)

## Features

- **Follows the geometry.** Fine layer steps on steep walls, wide treads on shallow slopes,
  perimeters and infill on flat tops that follow each top's outline. No tiling noise texture.
- **Filament materials.** PLA, Matte PLA, Silk PLA, PETG, ABS, Translucent PETG, TPU, Carbon
  Fibre and Wood Fill, with fibre flecks, streaks and glints for the filled filaments.
- **Slicer settings on the material.** Layer height, line width, perimeter count, infill angle
  and seam, all live.
- **Cycles and EEVEE.** A regular node material; objects that share a material share its
  settings.
- **Your mesh stays yours.** A modifier, not an edit: remove it to get the mesh back.

## Gallery

<p>
  <img src="docs/images/hero_plate.jpg" width="49%" alt="Parts on a plate: dome, cone, cylinder, stepped pyramid, two ramps">
  <img src="docs/images/hero_vases.jpg" width="49%" alt="Silk PLA and Translucent PETG vases, backlit">
</p>

Up close: steps on a dome, a cone and a 45° ramp, wide treads on a 10° ramp, flat tops with
perimeters and infill.

![Macros: dome, cone, steep ramp, shallow ramp, flat top, stepped pyramid](docs/images/details.jpg)

Filament materials, with the Carbon Fibre and Wood Fill filler at macro distance:

![Filament materials: PLA, Silk PLA, Translucent PETG, TPU, Carbon Fibre, Wood Fill](docs/images/filaments.jpg)

## Settings

On each filament material (*Material Properties → Surface*):

| Panel | Settings |
|---|---|
| Filament | Color, Roughness, Metallic, Subsurface, Transmission |
| Lines | Layer Height, Line Width, Perimeters, Top Infill Angle, Seam, Random Seam |
| Surface | Relief Strength, Layer Jitter, Line Jitter |
| Filler | Particles, Particle Size, Fibre Streaks, Tone Variation, Glints |

Every object that uses a material shares its settings; duplicate the material (or pick another
preset) to give an object its own. **Seam** sets the seam bulge (0 = smooth walls); the seam
goes where a ray from the part's centre towards the back (+Y) leaves each wall loop, or at a new
angle every layer with **Random Seam** at 1.
**Diagnostic View** shows what the shader sees: red = wall, green = perimeter line, blue = a
flat top's outline in use, yellow = seam.

The modifier adds the data the material reads (the outlines of flat tops, the part's centre and
smooth-shading data), marks the outline edges of flat tops sharp and assigns the material. Keep
it last in the stack.

**In your own materials:** the look is the *SliceField Look* node group (Shader Editor:
*Add → Group*). Its outputs are the full **Shader**, **Base Color**, **Roughness**, **Normal**
(world space, for any BSDF's Normal input) and the masks **Wall**, **Perimeter**, **Seam** and
**Outline Map**. Mix the Shader with paint or wear, or run decals through the Normal so they
follow the layer lines; then pick your material in the modifier's *Material* field.

![The look group in user materials: as is, a paint band over the group's Normal, primer on the Wall mask, the Perimeter mask tinted](docs/images/own_materials.jpg)

**Texture maps for other engines:** bake the material with Cycles (*Render Properties → Bake*)
like any other.

## Limits

- **Seams** go where the wall crosses a ray from the part's centre: a hole or island the ray
  misses gets none, and seams do not snap to corners.
- **Near-flat curved tops** (a dome's apex, the top of a head) estimate the outline from the
  slope; in close-ups the infill there can show oval patches.

## Coming from the add-on (0.4 and earlier)

Files made with the add-on keep rendering: everything the look needs is saved in the file (field
textures too, unless they were stored as external EXR files, which must stay next to it). To
switch an object over, delete its *FDM Phong* modifier and drop the SliceField asset on it.
The add-on's Slice & Apply, field textures and PBR export are gone; the look is the same model,
with the flat-top outlines now stored by the modifier.

## How it works

Per pixel, the shader rebuilds the printed staircase from the height and the surface normal.
On flat faces the modifier stores the nearest outline edges of that face's layer, so perimeters
and infill follow the outline; elsewhere the tread width follows from the slope. See
[docs/DESIGN.md](docs/DESIGN.md).

## Contributing

Bug reports and feature requests go to the
[issue tracker](https://github.com/FrederikHasecke/slicefield/issues), which also lists the
known limitations. To work on the node setup, start with [CONTRIBUTING.md](CONTRIBUTING.md). If
you render something with SliceField, a ⭐ helps others find it.

## License

The asset library (`SliceField.blend`, its thumbnails, the remote listing) is CC0 1.0, see
[library/LICENSE](library/LICENSE): use it in any project. The code that builds it is
GPL-3.0-or-later, see [LICENSE](LICENSE).
