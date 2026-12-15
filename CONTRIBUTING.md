# Contributing to SliceField

Pick something from the [open issues](https://github.com/FrederikHasecke/slicefield/issues) or
open one first for a larger change. Read [docs/DESIGN.md](docs/DESIGN.md) before changing the
shader or the modifier.

## Layout

- `slicefield/`: builds the node setup inside Blender. `look.py` is the shader group,
  `outline.py` the modifier, `library.py` the materials, asset marks and the saved file,
  `nodes.py` constants, settings, presets and node helpers. Not shipped: users get the built
  `SliceField.blend`.
- `library/`: what ships next to it: thumbnails (`previews/`) and the CC0 notice.
- `extension/`: the asset-library extension manifest (Blender 5.3+).
- `tests/`: the library test and the render regression check, both in Blender.
- `tools/`: build, publish, checks and the README renders.

## Setup and checks

No dependencies besides Blender. Run the checks through `tools/check.sh`, which caps threads
and queues parallel runs:

```bash
tools/check.sh            # build the library, append it into a fresh file, check the outlines
tools/check.sh render     # small Cycles + EEVEE renders vs tests/render/ref (CPU only)
```

Renders differ between Blender releases, so the references are per version
(`tests/render/ref/5.2/` and `5.3/`, both compared in CI). After an intended change to the
look, `tools/check.sh render --update` rewrites the references of the Blender it runs on: run
it on 5.2 and on 5.3 (`PATH=path/to/blender-5.2:$PATH tools/check.sh render --update`), look at
the changed images and commit them with the change. CI runs everything on Blender 4.2, 5.2
and 5.3.

Build the library, and lay out the remote library as GitHub Pages serves it:

```bash
blender -b --factory-startup --python tools/build_library.py -- --out out/library
python3 tools/publish_library.py library out/library out/slicefield-library-0.0.0.zip
python3 tools/publish_library.py site out/site out/slicefield-library-0.0.0.zip
tools/check.sh run blender -b --factory-startup --python-exit-code 1 \
    --python tools/check_site.py -- out/site
```

`tools/check_site.py` (Blender 5.3) is the check CI runs before every deploy: Blender's
downloader reads each listing from a local server, every listed file is there with its hash,
and the `.blend` holds exactly the listed assets. `python3 -m http.server -d out/site` serves
the site for a test by hand: add `http://127.0.0.1:8000/library/v0.0.0/` as a remote asset
library in Blender 5.2+. Each `.blend` in a remote library must be self-contained (textures
packed): the build packs all data and the library test checks that nothing external is left.
A browser opening the library URL gets `tools/library_page.html`, filled with the assets from
the listing. At `library/` that page comes from the checkout, not the release zip: after a change
to it or its images, `gh workflow run pages.yml --ref main` puts it online without a release.

The thumbnails are renders: after a change to the look, re-render them on the GPU and commit
them.

```bash
tools/check.sh run blender -b --factory-startup --python tools/render_previews.py
```

Commits are [Conventional Commits](https://www.conventionalcommits.org) (`feat:` minor, `fix:`
patch, `type!:` major; `docs`, `test`, `refactor`, `ci`, `chore` do not release), and CI rejects
other subjects on a PR. Put what a user should know in the `feat:`/`fix:` subject: only subjects
reach the changelog. release-please keeps a release PR open on `main` that bumps the version in
`extension/blender_manifest.toml` and writes [CHANGELOG.md](CHANGELOG.md); merging it tags the
release, and CI attaches the packed `SliceField.blend`, its catalog file, the extension zip and
the remote library zip (`slicefield-library-X.Y.Z.zip`) and publishes the remote library on
GitHub Pages (the repository's Pages source must be *GitHub Actions*).

Each version's library is fixed: release-please sets the manifest's `remote_url` to
`.../library/vX.Y.Z/`, CI attaches that library's zip to the release once and never replaces
it, and [.github/workflows/pages.yml](.github/workflows/pages.yml) rebuilds the whole Pages
site from the zips of all releases (a Pages deploy replaces the site), so every
`library/vX.Y.Z/` stays as it was released. The newest is also served at `library/`, the URL
Blender 5.2 users add by hand. The deploy stops if a version that is live has no zip, or if
any library fails `tools/check_site.py`. Every release needs its extension zip uploaded to
extensions.blender.org (see [docs/LISTING.md](docs/LISTING.md)), since only the new zip
points at the new library. Do not edit the changelog, the version or tags by hand. To force a
version, add a `Release-As: X.Y.Z` footer to a commit.

Rollback: a released library never changes, so a bad release is undone by the next one (a
`fix:` commit that reverts the change, then the release PR) and its upload. Until then,
`gh workflow run pages.yml --ref main -f latest=X.Y.Z` serves an older version at `library/`
for Blender 5.2 users; extensions stay on the library of their version.

## Scripting and headless runs

```python
import sys; sys.path.insert(0, "path/to/slicefield")  # this checkout
from slicefield import library
path = library.build_external("out/library")  # in a second Blender: the open file stays
library.apply(obj, path, "Silk PLA")          # what dragging the asset does
```

`tools/render_tests.py` renders test scenes with it; see its docstring for the options.

## Diagnostic View

The *Diagnostic View* input on the material replaces the look with what the shader sees:
red = riser/wall, yellow = seam, green = perimeter on a tread, blue = a flat top's outline in
use. Use it to tell a classification error from a shading error.

Seam placement lit (top) and in Diagnostic View (bottom):

![Seam placement: Rear and Random](docs/images/seam.jpg)

## Rendering the 3DBenchy

`docs/images/benchy_hero.jpg` is frame 25 of the presets shot of `tools/benchy_demo.py`.
Download the [3DBenchy](https://www.3dbenchy.com) (CC0, by Daniel Norée and Paulo Kiefe of
Creative Tools); the HDRIs are Blender's own (`datafiles/studiolights/world`, CC0 from
Poly Haven):

```bash
tools/check.sh run blender -b --factory-startup --python tools/benchy_demo.py -- \
    --stl 3DBenchy.stl --hdri-dir ~/blender/5.3/datafiles/studiolights/world \
    --shot presets --frame 25 --res 1920 --samples 128
```

The README video uses the clay, reveal, materials and macro shots. Render each on the GPU at
1920 px (an interrupted shot resumes), then compose the panels and captions and encode the mp4
and the README's animated AVIF into `out/benchy_video/` (needs numpy, Pillow, and ffmpeg with
libsvtav1).
The titles are printed, not typeset: `tools/lettering.py` lays capitals and digits down as
toolpaths in the colour of the filament on screen, and a dome gains one filament band per step:

```bash
for shot in clay reveal materials macro; do
  tools/check.sh run blender -b --factory-startup --python tools/benchy_demo.py -- \
      --stl 3DBenchy.stl --hdri-dir ~/blender/5.3/datafiles/studiolights/world \
      --shot $shot --res 1920 --samples 128
done
python3 tools/benchy_video.py
cp out/benchy_video/slicefield_video.avif docs/images/
```

## Rendering the gallery

`tools/readme_scenes.py` models the gallery's parts and renders them on the GPU: the bench and
the lampshade scene (1800 px), one part per filament, the close-ups and the look group in a
user's material (1000 px). The tools, plant, table, wall and light around them are CC0 models
from [Poly Haven](https://polyhaven.com); the script's header lists the folders `--props` must
hold. `--shots parts --only TPU` re-renders just that tile. `tools/identity.py` then lays out
`docs/images/` (needs numpy and Pillow):

```bash
tools/check.sh run blender -b --factory-startup --python tools/readme_scenes.py -- \
    --props ~/Downloads/polyhaven --samples 1024
python3 tools/identity.py gallery out/scenes
```

### Lettering and marks

The project's pictures share one look, drawn by `tools/lettering.py`: titles and filament names
are printed in the filament they name (or the default PLA blue), steps are counted in layers,
and type too small to show its beads is plain, under a strip of filament. `identity.py site`
writes the web page's wordmark, icon and step marks to `tools/site/`; `identity.py card` writes
`docs/images/social_card.jpg`, the link preview of the web page and, uploaded under *Settings →
Social preview*, of the repository.

## Rendering the export comparison

`docs/images/export_threejs.jpg` and `export_filaments.jpg` come from `tools/readme_export/`.
`bake.py` splits an HDRI ([Poly Haven Studio](https://polyhaven.com/a/poly_haven_studio), 4K EXR,
CC0) into a clamped environment, also the backdrop, and one sun lamp per lamp or window (the
light both renderers get), bakes the 3DBenchy's maps for five filaments with Cycles (4096
px, GPU), exports one `.glb` per filament with the cameras and renders the SliceField material
and the baked maps in Cycles. `web.py` renders the .glb files in three.js in headless Chrome
on the GPU (`--cpu`: SwiftShader, for a check only), prints each render's difference to Cycles and lays out the sheets
(`out/readme_export/compare_<filament>.jpg` shows Cycles, Cycles with the baked maps and
three.js side by side).

```bash
tools/check.sh run blender -b --factory-startup --python tools/readme_export/bake.py -- \
    --stl 3DBenchy.stl --hdri poly_haven_studio_4k.exr
tools/check.sh run python3 tools/readme_export/web.py docs/images
```
