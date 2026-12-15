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

![From a plain mesh to a printed 3DBenchy: drop SliceField on it, with no units to set, then swap filament materials in the modifier](docs/images/slicefield_video.avif)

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

1. **Orient** the mesh as it prints: the object's own +Z is the build direction and its lowest
   point sits on the bed. A part you turned in Object Mode prints as its mesh lies: apply the
   rotation (*Ctrl A → Rotation*) to print it as it stands. Afterwards move, turn, parent or
   animate the object freely: the layers stay on the part and nothing is sliced again.
2. **Drag *SliceField*** from the Asset Browser onto the object, or *Add Modifier → SliceField*.
3. **Check the units** in the modifier's *Model Units*. *Auto* reads an STL imported in mm as
   mm, with nothing to change in the scene: it takes the scene's Unit Scale once you have set
   one, and in a scene left at 1.0 it reads a part larger than 1 unit as mm and a smaller one
   as metres (the object's scale counts). Pick *Millimetres*, *Centimetres*, *Metres*,
   *Inches* or *Scene Units* to say it outright.
4. **Pick a filament** in the modifier's *Material* field, and set its colour in *Material
   Properties*.
5. **Render** in Cycles or EEVEE.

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
- **Sliced once.** The layers are fixed to the part like a real print. Moving or animating
  the object costs no time per frame.

## Gallery

<p>
  <img src="docs/images/bench.jpg" width="49%" alt="Printed parts in use on a workbench: planter, herringbone planetary gear, bowl of screws, shelf bracket">
  <img src="docs/images/evening.jpg" width="49%" alt="A lit Translucent PETG lampshade, Silk PLA chess pieces and a model car wheel with a TPU tyre">
</p>

Up close: perimeters that trace every gear tooth, steps that widen towards the top of a ball,
infill on flat tops and the filler of Carbon Fibre and Wood Fill.

![Close-ups: gear teeth, a pawn's ball head, a rook's battlements, a tyre, a bracket, a ribbed bowl](docs/images/details.jpg)

Filament materials, each on a part it suits:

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

The modifier adds the data the material reads (the outlines of flat tops, the part's centre,
its units and smooth-shading data), marks the outline edges of flat tops sharp and assigns the
material. Keep it last in the stack.

**In your own materials:** the look is the *SliceField Look* node group (Shader Editor:
*Add → Group*). Its outputs are the full **Shader**, **Base Color**, **Roughness**, **Normal**
(world space, for any BSDF's Normal input) and the masks **Wall**, **Perimeter**, **Seam** and
**Outline Map**. Mix the Shader with paint or wear, or run decals through the Normal so they
follow the layer lines; then pick your material in the modifier's *Material* field.

![The look group in user materials: as is, a paint band over the group's Normal, primer on the Wall mask, the Perimeter mask tinted](docs/images/own_materials.jpg)

## Export to other engines

Game engines, glTF viewers and three.js cannot run the node setup: bake it into texture maps
with Cycles (*Render Properties → Bake*), as for any procedural material.

1. **Unwrap** the mesh (*UV → Smart UV Project* is enough); the modifier keeps the UV map.
2. **Put the SliceField material in the object's material slot** as well: Bake looks for its
   target image in the slots, not in the material the modifier assigns.
3. **Bake one map at a time** into a new image in an *Image Texture* node, selected in that
   material:
   - **Base colour:** link the look group's *Base Color* output to the *Material Output*'s
     Surface, bake *Emit*, then link *Shader* back. (A *Diffuse* colour bake leaves out the
     metallic and transmissive part of the colour: Silk PLA bakes dark, Translucent PETG black.)
   - **Roughness:** bake *Roughness* into a Non-Color image.
   - **Normal:** bake *Normal* (tangent space) into a Non-Color 32-bit float image, saved as
     16-bit PNG.
   - **Ambient occlusion** (optional, once per mesh): bake *Ambient Occlusion*; it goes into the
     *Occlusion* input of a *glTF Material Output* node.
4. **Export:** wire the maps into a Principled BSDF (the normal map through a *Normal Map*
   node), set its Metallic and Transmission to the filament's values (*Filament* panel), pick
   that material in the modifier's *Material* field and export glTF, FBX or USD with
   modifiers applied.

Layer lines need a few texels per layer: the 3DBenchy unwrapped with Smart UV Project gets
0.038 mm texels at 4096 px, five per 0.2 mm layer. The three maps bake in 29 to 35 s per
filament on the GPU, the occlusion map in 19 s.

The maps carry colour, roughness, relief and occlusion; the light is the viewer's. Below, both
renderers get the same light: Blender's studio HDRI, its four softboxes as sun lamps
(directional lights with soft shadows in three.js). three.js has no bounce light, so shadowed
areas come out darker.

![The 3DBenchy in PLA: the SliceField material in Blender Cycles, and its baked .glb in three.js, product view and macro](docs/images/export_threejs.jpg)

Filaments with filler and metallic pigment carry over; translucent ones do not: three.js only
refracts what is behind the part, so against a plain backdrop a clear filament shows as a flat
tint. Cycles also scatters light inside the plastic.

![Silk PLA, Wood Fill, Carbon Fibre and Translucent PETG in Cycles (top) and baked in three.js (bottom)](docs/images/export_filaments.jpg)

Making the part double-sided or giving it a colour that deepens with depth (glTF volume
attenuation) only darkens it in three.js, and double-sided adds black patches on the roof. With
the HDRI behind the part, the studio's curtains and floor show through it, refracted, but
without the sparkle of the Cycles render.

![Translucent PETG in Cycles and in three.js: as exported, double-sided, with a depth colour of 10 and 4 mm, and with the HDRI behind it](docs/images/export_translucent.jpg)

## Limits

- **Seams** go where the wall crosses a ray from the part's centre: a hole or island the ray
  misses gets none, and seams do not snap to corners.
- **Near-flat curved tops** (a dome's apex, the top of a head) estimate the outline from the
  slope; in close-ups the infill there can show oval patches.

## Performance

SliceField against the same part with a plain Principled BSDF of the same colour, roughness,
metallic, transmission and subsurface (weight, scale and radius): same scene (one sun, plain
world), camera (the part fills 90 % of the frame), 1280 × 720, 128 samples, no adaptive
sampling or denoising. Render is one F12 render in Cycles on the GPU (scene sync, the modifier
and path tracing), median of 5 after a warm-up render; modifier is the object's evaluation
with the modifier minus without, median of 7.

| Part | Size (mm) | Triangles | Modifier | Render, plain | Render, SliceField |
|---|---|--:|--:|--:|--:|
| 3DBenchy | 60 × 31 × 48 | 225,154 | 89 ms | 0.81 s | 1.59 s (×1.97) |
| Sculpt (displaced icosphere) | 42.2 × 42 × 41.8 | 327,680 | 74 ms | 0.78 s | 1.38 s (×1.78) |
| Suzanne, smooth | 54.7 × 34.1 × 39.4 | 968 | 0.7 ms | 0.68 s | 1.08 s (×1.57) |
| Plate | 200 × 200 × 2 | 12 | 7.7 ms | 0.60 s | 1.04 s (×1.74) |
| Bracket (CAD, bevelled) | 60 × 40 × 20 | 6,760 | 45 ms | 0.91 s | 1.70 s (×1.87) |

Blender 5.3.0, NVIDIA GeForce RTX 3080 Ti (OptiX), Intel Core i7-13700K limited to 2 threads.
The modifier splits large flat faces (the plate's 12 triangles become 24,584, the bracket's
6,760 become 72,716). Made with
`tools/check.sh run blender -b --factory-startup --python tools/perf.py -- --stl 3DBenchy.stl`.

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
