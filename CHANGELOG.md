# Changelog

All notable changes to FDM SliceField. Versions follow the extension manifest
(`fdm_slicefield/blender_manifest.toml`); a `vX.Y.Z` tag publishes that version's
section below as the GitHub release notes.

## [Unreleased]

### Added
- The look is now a node group per object (`FDM_SliceField_<object>`) with Shader, Base Color,
  Roughness, Normal and mask (Wall, Perimeter, Seam, Outline Map) outputs, for use in your own
  materials. The SliceField material only shows the group, so it can be edited; slicing again
  rebuilds the group in place and keeps both that material and user materials wired to it.
  Older files render as before; slice again to get the group.
- The settings panels are also in *Properties → Material → SliceField*.
- Seam: *None* option for renders that should not show the zits. Walls stay smooth; the seam
  texture is still written (all empty), so the field layout is unchanged.
- `tools/benchy_demo.py` and `tools/benchy_video.py`: a 3DBenchy tutorial scene (STL import,
  millimetre units, slicing, six filament presets, four HDRI lights, macro) rendered with Cycles
  on the GPU, and the captioned video, embedded in the README quick start.
- Render regression check (`tools/check.sh render`, run in CI on Blender 5.2): a fixed scene
  rendered small with Cycles and EEVEE on the CPU, compared with reference images in
  `tests/render/ref/`.

### Changed
- README reorganised for users: download link and install at the top, one gallery, Blender
  4.2–5.3 badge. Developer setup, Diagnostic View and the *FDM Phong* details moved to
  `CONTRIBUTING.md`; known limitations live in the issue tracker. `docs/DESIGN.md` keeps the
  current model only.
- The N-panel tab, panel title and add-on name are now "SliceField" instead of "FDM". Data-block
  names (node group, modifier, materials) are unchanged, so older files open as before.
- The Slice & Apply tooltip, the README and `CONTRIBUTING.md` explain the *FDM Phong* modifier
  that slicing adds and why it has to stay.

### Fixed
- Blender 5.3: the layer and bead relief was missing (flat, evenly lit surface in Cycles and
  EEVEE). 5.3 added a hidden input to the Vector Transform node, so the shading normal went
  into the wrong socket. Objects sliced in 5.3 with 0.3.0 need slicing again; files sliced in
  older Blender versions were not affected.

## [0.3.0] - 2026-11-24

### Added
- **Seam** (*Set before slicing*): *Rear*, *Aligned* (default) or *Random*, chosen per
  loop from the slice. Walls get a small zit at the seam, varying per layer; Diagnostic
  View shows it in yellow. Each slice adds a third field texture (`_seam.exr`, the index's
  size: as much memory again as the index, counted in the panel's MB). Objects sliced
  with an older version show no seam until sliced again.
  Python: `apply_to(obj, seam="REAR")`, `build_fields` now also returns the seam texture.
- Filament presets: Carbon Fibre, Translucent PETG, Wood Fill and TPU. Translucent PETG
  and TPU set roughness and subsurface only. Carbon Fibre and Wood Fill also set Color and
  the new filler look below; every preset resets the filler look to off.
- **Filler** settings (Filament-filled looks): Particles and Particle Size (fibre or
  sawdust flecks), Fibre Streaks (fine lines along the extrusion, tinting and tilting the
  normal), Tone Variation (varies along each bead, independent per layer and road) and
  Glints (sparse specular flecks).
  All default to 0, which renders exactly as before at the same cost. Older files keep
  their material until sliced again; the preset menu adds the settings to an older
  settings group.
- **Field Storage** option (*Set before slicing*). The default, *Packed in .blend*,
  keeps the field textures inside the .blend, so the file can be shared or sent to a
  render farm as is, and unsaved files no longer lose their fields on restart.
  *External EXR Files* keeps the previous behaviour.
- **Remove FDM Material** (× next to the slice info): restores the object's own materials
  and removes the FDM Phong modifier. Python: `remove_from(obj)`.
- **Use 1 Unit = 1 mm** button in the oversize warning: when a selected mesh would print
  over 2 m with *Scene Units* (typically an STL/3MF imported at scale 1), one click sets
  *Model Units* to *1 Unit = 1 mm*. The warning now checks the whole selection, not only
  the active object.
- CI on Blender 4.2 LTS and 5.2 LTS; tagged versions build and publish the zips.
- `pytest` suite for the field maths in `core.py` (`build_fields`, `lookup`,
  `phong_points`, `self_check`), runnable without Blender and run in CI.

### Changed
- README reorganised for users: download link and install at the top, one gallery, Blender
  4.2–5.3 badge. Developer setup, Diagnostic View and the *FDM Phong* details moved to
  `CONTRIBUTING.md`; known limitations live in the issue tracker. `docs/DESIGN.md` keeps the
  current model only.
- **Translucent PETG** now uses a new **Transmission** setting (Filament panel, default 0)
  instead of subsurface alone, so light passes through thin walls and edges. Every preset
  resets it. Objects sliced with an older version keep the old material until sliced again.
- **Field textures take a quarter of the memory.** Blender holds every float image as
  RGBA float32, so the old 1-channel atlas wasted three of four channels. Four field
  blocks now share each texel. A 150 mm cube: atlas 338 MB → 84 MB in RAM; Blender's
  process memory after a render 551 → 291 MB (Cycles), 722 → 550 MB (EEVEE). Renders are
  unchanged. Objects sliced before keep working; slice again to get the smaller format.
- The panel shows the real memory of the field textures (it showed the half-float file
  size, about 1/8 of the RAM used) and warns above 1 GB.
- Dev scripts (`slicefield.py`, `render_tests.py`, `gallery.py`, `wheels.py`) moved to
  `tools/`; run them as `tools/<name>.py`.
- Slicing no longer freezes Blender. The field computation runs on a worker thread while
  the panel and status bar show progress; the view can still be navigated and **Esc**
  cancels. One object that fails to slice no longer stops the others; scripts
  (`bpy.ops.fdm_sf.slice()`, `apply_to`) still slice synchronously.
- Slicing no longer deletes the mesh's materials. The FDM material is linked to the
  object in every slot; the mesh keeps its own materials (multi-material meshes keep their
  slots and face assignments). Per-object material overrides are saved on the first slice
  and restored by *Remove*.

### Fixed
- Triangle-shaped patches in the glossy highlights of coarse smooth meshes (a zigzag
  boundary across slow slopes, vertical streaks at seam zits). A tread's mirror ray that
  would dip below the surface is now blended to the smooth surface normal in the shader,
  so Cycles no longer bends the normal per facet of the render mesh. Objects sliced with
  an older version keep the old material until sliced again.
- Slicing used the viewport modifier settings, so a Subdivision with Levels Viewport 1 and
  Render 2 was sliced coarser than Cycles renders it. Slicing now evaluates the mesh with
  each modifier's render settings (Levels Render, *Show in Render*) and restores the
  viewport settings afterwards (the staleness check ignores these temporary edits). Objects
  sliced before this fix show as stale only if their viewport and render settings differ;
  slice again to update.
- Linked duplicates (Alt+D, shared mesh) shared one FDM material, so all of them showed
  the fields of whichever was sliced last. Each object now gets its own. In 0.2.0 files,
  slicing again or removing one duplicate leaves the others' material in place.
- Slicing failed on Blender 4.2–4.5 (new materials have no node tree there).
- Two .blend files in the same folder with objects of the same name overwrote each
  other's field EXRs. External fields are now named `<blend>_<object>_atlas.exr` and use
  blend-relative paths.
- Slicing again (also after renaming the object) no longer leaves orphaned field
  images behind.
- The staleness check no longer runs on frame changes (playback, scrubbing, animation
  renders) or during renders, so armature-deformed and other animated meshes are not
  re-hashed every second or flagged stale. Editing geometry is still detected. The check
  itself reads only the geometry it hashes: 0.30 s -> 0.15 s per 1M triangles.
- EEVEE and the viewport showed perimeter lines in the wrong places on parts with more
  than 2048 field blocks (e.g. a 150 mm cube): Blender uploaded the block index as half
  floats. The index is now full precision; older files are fixed when opened.
- Objects whose names differ only in punctuation (`Part.001`, `Part_001`) overwrote each
  other's external field EXRs.
- One object that cannot be sliced (no faces, linked from a library, too large) no longer
  cancels the whole selection with a Python traceback: the others are sliced and the
  failure is reported per object.
- "Mesh changed: slice again" now also shows after reopening a file whose mesh was
  edited after slicing.
- Very large parts fail with a clear message instead of a field index wider than the
  GPU texture limit.

## [0.2.0]

First version tracked in git.
