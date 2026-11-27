# Contributing to SliceField

Pick something from the [open issues](https://github.com/FrederikHasecke/slicefield/issues) or
open one first for a larger change. Read [docs/DESIGN.md](docs/DESIGN.md) before changing the
shader or the fields.

## Layout

- `fdm_slicefield/`: the extension. `core.py` holds slicing, fields and the material,
  `__init__.py` the N-panel and operators.
- `tests/`: the Blender-free pytest suite for `core.py` and the render regression check.
- `tools/`: dev scripts (wheels, checks, headless slicing and renders).

## Setup and checks

Fetch the shapely wheels once, then run the checks through `tools/check.sh`, which caps threads
and queues parallel runs:

```bash
python3 tools/wheels.py download && python3 tools/wheels.py vendor --python 3.13
tools/check.sh core       # pytest, field maths without Blender
tools/check.sh            # core + in-Blender field check
tools/check.sh addon      # adds manifest validation and test_addon.py
tools/check.sh render     # small Cycles + EEVEE renders vs tests/render/ref (CPU only)
tools/check.sh ui         # disable and quit mid-slice/mid-bake with real modal operators (opens a window)
```

`ui` needs a desktop session: the modal operators and their event timers only run in a Blender
with a window. It draws with Mesa's software OpenGL and is not part of CI.

The add-on itself never touches `sys.path`. `tools/check.sh` (and CI) put the checkout and
`.vendor/` on `PYTHONPATH` and start Blender with `--python-use-system-env`; do the same for a
bare `blender` run from a checkout. The pytest suite adds `.vendor/` in `tests/conftest.py` when
shapely is not installed.

After an intended change to the look, `tools/check.sh render --update` rewrites the references
(on Blender 5.2, the version CI compares on); commit them with the change. CI runs everything on
Blender 4.2, 5.2 and 5.3.

Build the release zips with:

```bash
mkdir -p dist  # extension build does not create it
blender -b --command extension build --source-dir fdm_slicefield --output-dir dist --split-platforms
```

CI then installs the linux-x64 zip into a clean profile and uses it; run the same on a zip you built
(`tools/check.sh run python3 tools/smoke_zip.py dist/<linux_x64 zip>`).

Commits are [Conventional Commits](https://www.conventionalcommits.org) (`feat:` minor, `fix:`
patch, `type!:` major; `docs`, `test`, `refactor`, `ci`, `chore` do not release), and CI rejects
other subjects on a PR. Put what a user should know in the `feat:`/`fix:` subject: only subjects reach the changelog. release-please
keeps a release PR open on `main` that bumps the manifest version and writes
[CHANGELOG.md](CHANGELOG.md); merging it tags and publishes the release. Do not edit the
changelog, the manifest version or tags by hand. To force a version, add a `Release-As: X.Y.Z`
footer to a commit. The extensions.blender.org listing text, image choice and reviewer notes are in
[docs/LISTING.md](docs/LISTING.md); update them with any change to what the add-on stores or does.

## Scripting and headless runs

```python
import slicefield  # with tools/ on sys.path
slicefield.apply_to(obj, h=0.2)
slicefield.bake_pbr(obj, "//textures", size=4096)  # PNG maps + "<object> PBR" material
```

`tools/slicefield.py` slices headless and `tools/render_tests.py` renders test scenes; see their
docstrings for the options.

`tools/pbr_export/` checks the PBR export outside Blender: `export.py` bakes the 3DBenchy
(the look, and a paint band mixed over it) through the add-on's background bake, exports both
as `.glb` and renders them with Cycles; `web_renders.py` renders the `.glb` files in three.js
and Babylon.js (headless Chrome) and writes side-by-side sheets.

## Diagnostic View

The Diagnostic View toggle in the panel replaces the look with what the shader sees:
red = riser/wall, yellow = seam, green = perimeter on a tread, blue = atlas hit. Use it to tell a
classification error from a shading error.

Seam placement lit (top) and in Diagnostic View (bottom):

![Seam placement: Rear, Aligned, Random](docs/images/seam.jpg)

## The FDM Phong modifier

Slicing adds a Geometry Nodes modifier named *FDM Phong*, pinned last in the stack. It stores
per-corner normals that the material reads at render time to round off coarse smooth-shaded
meshes, matching the rounded surface the slice was cut from. Without it, layer lines and
outlines on those meshes come out faceted. It reads the final mesh, so modifiers above it
(Bevel, Subdivision, Weighted Normal) still count; on flat-shaded meshes it has no effect. The
**×** next to the slice info removes it together with the material.

## Rendering the 3DBenchy tutorial

The README video and stills come from `tools/benchy_demo.py` (scene and frames) and
`tools/benchy_video.py` (captions and encoding). At 1920×1080, 128 samples, denoised, the 780
frames took 1.5 h on one RTX 3080 Ti, plus 30 s of slicing. Download the
[3DBenchy](https://www.3dbenchy.com) (CC0, by Daniel Norée and Paulo Kiefe of Creative Tools) and four CC0 HDRIs from
[Poly Haven](https://polyhaven.com/hdris) (`studio.exr`, `sunrise.exr`, `city.exr`,
`courtyard.exr` in one folder), then:

```bash
tools/check.sh run blender -b --factory-startup --python tools/benchy_demo.py -- \
    --stl 3DBenchy.stl --hdri-dir path/to/hdris --shot all --res 1920 --samples 128 --denoise
python3 tools/benchy_video.py
```

## Rendering the filament gallery

`docs/images/filaments.jpg` comes from `tools/readme_filaments.py`: one sliced Suzanne per
preset at 1000 px and 384 samples on the GPU, then a Pillow step that lays out the sheet.
`--only SILK_PLA,TPU` re-renders just those tiles into the same folder.

```bash
tools/check.sh run blender -b --factory-startup --python tools/readme_filaments.py
python3 tools/readme_filaments.py out/filaments docs/images/filaments.jpg
```
