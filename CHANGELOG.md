# Changelog

All notable changes to FDM SliceField. Versions follow the extension manifest
(`fdm_slicefield/blender_manifest.toml`); a `vX.Y.Z` tag publishes that version's
section below as the GitHub release notes.

## [Unreleased]

### Added
- **Field Storage** option (*Set before slicing*). The default, *Packed in .blend*,
  keeps the field textures inside the .blend, so the file can be shared or sent to a
  render farm as is, and unsaved files no longer lose their fields on restart.
  *External EXR Files* keeps the previous behaviour.
- CI on Blender 4.2 LTS and 5.2 LTS; tagged versions build and publish the zips.

### Fixed
- Slicing failed on Blender 4.2–4.5 (new materials have no node tree there).
- Two .blend files in the same folder with objects of the same name overwrote each
  other's field EXRs. External fields are now named `<blend>_<object>_atlas.exr` and use
  blend-relative paths.
- Slicing again (also after renaming the object) no longer leaves orphaned field
  images behind.

## [0.2.0]

First version tracked in git.
