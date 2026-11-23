# Changelog

All notable changes to FDM SliceField. Versions follow the extension manifest
(`fdm_slicefield/blender_manifest.toml`); a `vX.Y.Z` tag publishes that version's
section below as the GitHub release notes.

## [Unreleased]

### Added
- Filament presets: Carbon Fibre, Translucent PETG, Wood Fill and TPU. Translucent PETG
  and TPU set roughness and subsurface only. Carbon Fibre and Wood Fill also set Color and
  the new filler look below; every preset resets the filler look to off.
- **Filler** settings (Filament-filled looks): Particles and Particle Size (fibre or
  sawdust flecks), Fibre Streaks (fine lines along the extrusion, tinting and tilting the
  normal), Tone Variation (low-frequency mottling) and Glints (sparse specular flecks).
  All default to 0, which renders exactly as before at the same cost. Older files keep
  their material until sliced again; the preset menu adds the settings to an older
  settings group.
- **Field Storage** option (*Set before slicing*). The default, *Packed in .blend*,
  keeps the field textures inside the .blend, so the file can be shared or sent to a
  render farm as is, and unsaved files no longer lose their fields on restart.
  *External EXR Files* keeps the previous behaviour.
- **Remove FDM Material** (× next to the slice info): restores the object's own materials
  and removes the FDM Phong modifier. Python: `remove_from(obj)`.
- CI on Blender 4.2 LTS and 5.2 LTS; tagged versions build and publish the zips.

### Changed
- Slicing no longer freezes Blender. The field computation runs on a worker thread while
  the panel and status bar show progress; the view can still be navigated and **Esc**
  cancels. One object that fails to slice no longer stops the others; scripts
  (`bpy.ops.fdm_sf.slice()`, `apply_to`) still slice synchronously.
- Slicing no longer deletes the mesh's materials. The FDM material is linked to the
  object in every slot; the mesh keeps its own materials (multi-material meshes keep their
  slots and face assignments). Per-object material overrides are saved on the first slice
  and restored by *Remove*.

### Fixed
- Linked duplicates (Alt+D, shared mesh) shared one FDM material, so all of them showed
  the fields of whichever was sliced last. Each object now gets its own. In 0.2.0 files,
  slicing again or removing one duplicate leaves the others' material in place.
- Slicing failed on Blender 4.2–4.5 (new materials have no node tree there).
- Two .blend files in the same folder with objects of the same name overwrote each
  other's field EXRs. External fields are now named `<blend>_<object>_atlas.exr` and use
  blend-relative paths.
- Slicing again (also after renaming the object) no longer leaves orphaned field
  images behind.

## [0.2.0]

First version tracked in git.
