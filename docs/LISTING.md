# extensions.blender.org listing

Text for the upload form, pasted in by hand. Keep it in step with the add-on and the README.

## Description

```markdown
**Make any mesh look 3D printed, in one click.** SliceField slices your model like a real FDM
print and renders layer lines, perimeters, top infill, seams and bead relief in the shader. No
UVs, no remeshing, no changes to your mesh. Works in Cycles and EEVEE.

Tutorial video: https://github.com/user-attachments/assets/f7dd9447-becc-44bb-a389-ed75017f8ed7

### What it does

- **Slice & Apply** (3D Viewport → Sidebar → SliceField) slices the selected meshes in their
  current orientation (+Z is the build direction) in short steps between UI events, so Blender
  stays usable while it runs, and takes 0.3-40 s per part. Esc cancels.
- Filament presets (PLA, Matte PLA, Silk PLA, PETG, ABS, Translucent PETG, TPU, Carbon Fibre,
  Wood Fill) and live settings: color, roughness, line width, perimeters, relief, jitter.
- **Bake PBR Maps** (panel *Export PBR Maps*) bakes the look to PNG maps for game engines and
  other tools.

### What it changes in your file

- **Materials:** slicing *replaces the material slots* of the objects with a SliceField
  material and adds a node group per object (`FDM_SliceField_<object>`). The **×** in the panel
  (Remove) brings the original materials back and deletes the modifier. The add-on finds its
  own node groups and materials by a custom-property marker, not by name, so a data-block of
  yours with the same name is never reused or overwritten.
- **Modifier:** it adds a Geometry Nodes modifier named *FDM Phong* and keeps it last in the
  stack. The material needs it for smooth shading on smooth-shaded meshes.
- **Field textures:** the per-layer slice data is *packed into the .blend*. This can reach
  hundreds of MB, and above 1 GB per part on large or fine models; the panel shows the size
  after slicing and warns above 1 GB. Set *Storage* to *External EXR Files* to write EXR files to
  `//slicefield_fields/` next to the .blend instead.
- **Bake PBR Maps** saves a temporary copy of the .blend, bakes in a *second Blender process*
  on that copy (so it needs about as much memory again while it runs), and writes PNG files to
  the folder you choose. The copy is deleted afterwards. Esc cancels and stops the process.
  The bake also changes the baked objects: it adds a UV map named *SliceField Bake* to the mesh
  (Smart UV Project, made the active UV map; your render UV map stays as it was, unless the mesh
  had none) and creates a material named *<object> PBR*, with a fake user, on the baked maps.
  *Active UV Map* in the bake settings bakes into your own map instead.

### Platforms and requirements

Blender 4.2 or newer. Windows (x64), macOS (Apple Silicon and Intel), Linux (x64 and ARM).
There is no Windows-ARM build: the bundled geometry library, shapely, publishes no wheel for
that platform.

### Network and privacy

SliceField makes no network connections and has no updater. It does not need *Allow Online
Access*. It reads and writes only the .blend, `//slicefield_fields/` (if you choose external
storage) and the PBR map folder you pick, plus temporary files in the temp folder: the
field EXRs until they are packed and the bake's copy of the .blend, both deleted afterwards.
External storage in a file that was never saved also writes to the temp folder; slicing warns
about it.

### Credits

3DBenchy, used in the preview images and the video, is public domain (CC0 1.0) by Daniel Norée
and Paulo Kiefe of Creative Tools (https://www.3dbenchy.com). HDRIs in the tutorial video are
CC0 from Poly Haven (https://polyhaven.com). Bundled library: shapely (BSD-3-Clause, with
GEOS, LGPL-2.1).

Source and issues: https://github.com/FrederikHasecke/slicefield · GPL-3.0-or-later.
```

## Images

From `docs/images/`, in this order: `benchy_hero.jpg` (featured, 16:9), `hero_plate.jpg`,
`hero_vases.jpg`, `filaments.jpg`, `details.jpg`, `own_materials.jpg`.

## Upload notes for the reviewer

Version *Notes* field:

```text
SliceField slices meshes and renders the result as a node material. Things a reviewer might
want explained:

- Threads: the add-on starts no Python threads and does not import threading. Slicing runs on
  Blender's main thread: core.fields_steps is a generator, and the modal operator's timer runs
  it for about 20 ms per tick and then hands control back to Blender (a step is at most 31 ms
  on the 3DBenchy at 225,706 triangles; reading the mesh, 0.49 s, blocks longer). Esc drops the
  half-done object. The bake's progress is read from a log file of the second Blender on the
  operator's timer, not from a pipe with a reader thread. See DESIGN.md, note 11.
- Subprocess: Bake PBR Maps runs a second Blender (bpy.app.binary_path, background mode) on a
  temporary saved copy of the .blend. Cycles baking blocks its process, so the UI would freeze
  for the whole bake and could not be split into short steps; in a second process Esc just
  stops it. The temp folder is under the system temp dir and is removed afterwards.
- Disabling the extension: unregister() drops a running slice (the half-done object is
  removed), kills the bake process, removes its temp .blend copy and log, and removes the
  timers and modal handlers. Quitting Blender mid-slice or mid-bake stops the work too: on
  exit Blender calls the running operator's cancel() and then unregister(). An atexit hook
  stops a bake that is still running if Python exits without them.
- Data-blocks: the node groups and the PBR material are found by a custom-property marker, not
  by name, so same-named data-blocks of the user or from a library are not reused. Unmarked ones
  from files saved by earlier versions are accepted by name and type and get the marker on the
  next slice or bake.
- Wheels: the only binary files in the zip are the unmodified PyPI wheels of shapely 2.1.2
  (BSD-3-Clause; the GEOS library inside is LGPL-2.1), bundled per platform as the add-on
  guidelines describe for third-party modules (cp311 for Blender 4.2-4.5, cp313 for 5.x). All
  of SliceField's own code is Python. The wheels' copyright holders are in the manifest's
  copyright list (Terms of Service 1.3). The zip has no images, fonts or other assets that
  Terms of Service 1.2 would require to be CC0. shapely provides the STRtree nearest-segment
  distances that fill the field atlas (core.fields_steps, DESIGN.md note 2), and the loop
  merging and point projection that place the seams. tools/wheels.py downloads the wheels from
  PyPI and rewrites the manifest list. Windows-ARM is not listed because shapely has no wheel
  for it.
- Permissions: "files" because the add-on writes EXR field textures next to the .blend
  (external storage), PNG maps to a folder the user picks and a temporary .blend copy for
  baking. No network use.
- The zip holds only fdm_slicefield/ (code, manifest, wheels), no images or other assets.
- A .blend saved with SliceField carries its settings, a shared node group and (by default)
  packed field textures; this is stated in the description.
```
