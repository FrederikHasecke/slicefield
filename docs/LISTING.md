# extensions.blender.org listing

Text for the upload form of the asset-library extension (`extension/`), pasted in by hand.
Keep it in step with the asset and the README.

## Before the first upload

1. Pages: *Settings → Pages → Source: GitHub Actions* (`.github/workflows/pages.yml` deploys
   there).
2. A release is out whose manifest has a versioned `remote_url`
   (`https://frederikhasecke.github.io/slicefield/library/vX.Y.Z/`; 1.0.1 and older point at
   the moving `library/` and must not be uploaded), and its library answers there:
   `blender -b -c asset_listing download https://frederikhasecke.github.io/slicefield/library/vX.Y.Z/`
   lists 10 assets. The reviewer installs the extension and needs the library online.
3. Install `slicefield-<version>.zip` from that release in Blender 5.3 (drag and drop), check
   the SliceField library shows in the Asset Browser and that dragging the modifier onto a
   mesh works with Online Access on.
4. Request upload access: for now only authorized users can submit asset libraries. Open an
   *Asset Library Request* at
   https://projects.blender.org/infrastructure/extensions-website/issues/new?template=.gitea%2fissue_template%2fasset_library.yaml
   with the name, tagline, website (the repository), the `remote_url` (say that each version
   uses its own folder `library/vX.Y.Z/` under `https://frederikhasecke.github.io/slicefield/library/`
   that never changes after its release), the number of assets
   (10) and their total size (`asset_size_bytes` in `_v1/asset-index.json`), and your
   extensions.blender.org profile. The upload form opens once access is granted.
5. Upload that zip at https://extensions.blender.org/submit/ (Blender ID). The manifest sets
   name, tagline, licence (CC0-1.0), tags and Blender 5.3 minimum; paste the description
   and notes below and add the images.

## Every release

Upload the release's `slicefield-<version>.zip` as a new version of the extension. Its
`remote_url` is that release's own library, `library/vX.Y.Z/`, which CI checked and published
and which never changes afterwards; extensions installed from an older version keep their
library until users update. New versions of a listed extension go live without another review
(the platform approves them on upload), so install the zip in Blender 5.3 and check the
library first, as in step 3.

A broken release is not patched in place: release a fix as the next version and upload it. A
platform moderator can disable a single version. `library/` (Blender 5.2 users) can go back to
an older version at once with `gh workflow run pages.yml --ref main -f latest=X.Y.Z`.

## Description

```markdown
**Make any mesh look 3D printed.** SliceField is a CC0 asset library: one Geometry Nodes
modifier and a set of filament materials. Drop the modifier on a mesh and it renders layer
lines, perimeters and infill on flat tops, seams and bead relief. All nodes: no Python, nothing
to bake. Works in Cycles and EEVEE.

### What it does

- Installing it adds the *SliceField* online asset library (Preferences → File Paths → Asset
  Libraries). The extension itself holds no code and no assets.
- Drag *SliceField* from the Asset Browser onto a mesh (or Add Modifier → SliceField), then
  pick a filament material in the modifier: PLA, Matte PLA, Silk PLA, PETG, ABS, Translucent
  PETG, TPU, Carbon Fibre, Wood Fill. Settings (colour, layer height, line width, perimeters,
  seam, relief, filler) are on the material.
- The bed is world Z = 0 and the build direction world +Z. The modifier's *Model Units* sets
  the mesh's units; *Auto* reads an STL imported in mm as mm without changing the scene.

### What it changes in your file

- Dragging the asset appends the *SliceField* node group, the *SliceField Look* shader group
  and the picked material into the file, as any asset does.
- The modifier assigns the picked material, marks the outline edges of flat tops sharp and adds
  attributes (`sf_*`) the material reads. Remove the modifier to undo all of it.

### Network

Blender downloads the library's listing and, when you use an asset, `SliceField.blend` from
https://frederikhasecke.github.io/slicefield/library/ (GitHub Pages), as for any online asset
library. Each version of the extension uses its own folder there (`library/vX.Y.Z/`), which
never changes after its release: updating the extension updates the assets. The assets run no
scripts.

### Credits

3DBenchy, used in the preview images, is public domain (CC0 1.0) by Daniel Norée and Paulo
Kiefe of Creative Tools (https://www.3dbenchy.com). HDRIs, tools, plant and surfaces around the
printed parts: CC0 from Poly Haven (https://polyhaven.com).

Source and issues: https://github.com/FrederikHasecke/slicefield · assets CC0 1.0, code
GPL-3.0-or-later.
```

## Images

From `docs/images/`, in this order: `benchy_hero.jpg` (featured, 16:9), `bench.jpg`,
`evening.jpg`, `filaments.jpg`, `details.jpg`, `own_materials.jpg`.

## Upload notes for the reviewer

Version *Notes* field:

```text
SliceField is an asset library (type asset-library): the zip is only the manifest pointing at
https://frederikhasecke.github.io/slicefield/library/vX.Y.Z/ (this version's number), a
static GitHub Pages folder with SliceField.blend, its catalog file and the listing generated by
`blender -c asset_listing generate`. All assets are CC0 1.0.

- The folder is fixed for this version: it is rebuilt on every deploy from the zip attached
  once to the GitHub release (slicefield-library-X.Y.Z.zip, never replaced), and later
  versions get their own folders. What you review is what users of this version get.

- No scripts: the assets contain no Python. The one driver (scene unit scale, in the shader
  group) is an Averaged Value driver with a Context Property variable, not a Python
  expression, so no scripts permission is declared.
- SliceField.blend is self-contained (all data packed, no linked files). It is built with
  Blender 4.2 from the generator in the repository (tools/build_library.py) and also
  attached to each GitHub release for Blender 4.2-5.2.
```
