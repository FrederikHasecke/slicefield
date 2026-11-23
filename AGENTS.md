## Repository

- `fdm_slicefield/` is the extension: `core.py` (slicing, fields, material),
  `__init__.py` (N-panel, operators). `tools/` holds the dev scripts, `tests/` the
  Blender-free pytest suite for `core.py`. Blender
  4.2 minimum (cp311 up to 4.5, cp313 for 5.x); shapely is bundled, NumPy comes
  with Blender. No other runtime dependencies.
- `docs/DESIGN.md` holds the model and the approaches it replaced: read it
  before changing the shader or the fields. README "Known gaps" is the
  priority list.
- Generated files go in ignored `out/` (the `tools/render_tests.py` default).
- Saved .blend files carry the `fdm_sf` properties, the shared settings node
  group and packed field textures. A change to what they store must not break
  opening an older file; slicing again is the upgrade path, no converters
  unless asked. Note it in the CHANGELOG.

## Checks

- Once per checkout: `python3 tools/wheels.py download`, then
  `python3 tools/wheels.py vendor --python 3.13`. A git worktree has no `.vendor/`:
  link the main checkout's instead,
  `ln -s "$(git rev-parse --path-format=absolute --git-common-dir)/../.vendor" .vendor`.
- Field maths without Blender: `pytest` (needs numpy, shapely, pytest; the vendored
  shapely is cp313, so use a venv on another Python).
- Field maths in Blender: `blender -b --factory-startup --python-exit-code 1 --python tools/slicefield.py -- --check`
- Add-on: `blender -b --factory-startup --python-exit-code 1 --python test_addon.py`
- Manifest: `blender --command extension validate fdm_slicefield`. `tools/wheels.py
  download` rewrites its wheel list; CI fails when the committed one differs.
- CI runs these on Blender 4.2 and 5.2; the local Blender is 5.2. A change to
  Blender API use (nodes, materials, images, packing) is reported as checked on
  5.2 only unless it ran on 4.2.
- Use the cheapest check that could refute the claim: a numeric check of the
  `core.py` function or `--check`, then `test_addon.py`, then one
  `tools/render_tests.py` render of one object at low resolution and samples. Full
  renders, multi-object scenes and gallery sheets only on request.
- Verify with real Blender and real slicing, not mocks. Never loosen a
  tolerance or assertion, or drop a case, to get a pass.

## Visual changes

- A finished render shows only that it ran, and an image difference only that
  something changed. Compare against the expected effect: same scene, camera,
  engine and samples, with the effect off or on `main`.
- Judge bead, line and seam effects in native-size crops (macro views), not in
  downscaled sheets. Diagnostic View shows the classification (red riser/wall,
  green perimeter on a tread, blue atlas hit).
- `tools/render_tests.py` renders Cycles. A shader change that can differ in EEVEE
  (texture taps, normals, derivatives) gets one EEVEE render, or is reported
  as Cycles only.
- Give the before/after crops as absolute paths under `out/`, with the number
  when one was measured.

## Runtime

- Shader cost per pixel (nodes, atlas taps) and prep time per part are costs
  like visual error. Every change keeps or moves toward the render time of a
  plain material.
- Report prep time and render time (same scene, resolution, samples) before
  and after, next to the visual gain. Never multiply either for an effect that
  does not show in a normal product or macro shot, or that covers one edge
  case: take the cheap approximation and state the leftover as accepted.

## Writing

- Keep the diff to the task; no drive-by refactors or speculative settings.
- Comments only for non-obvious reasons.
- Docs describe current behaviour in `README.md` and `docs/DESIGN.md`; new
  pages only on request. Fixing a known gap updates that list.
- User-visible changes get an entry under `## [Unreleased]` in `CHANGELOG.md`.
- Numbers in docs, commits and PRs come from a command run for the change or
  a cited file.
- Final report: what changed, the evidence (command and result), what was not
  verified.

## Git

- Branches: `<type>/<short-kebab-description>` (`feat`, `fix`, `docs`,
  `refactor`, `test`, `chore`, `ci`). Rename generated names (`claude/...`,
  worktree names) with `git branch -m` before the first push; never rename a
  branch with an open PR (GitHub closes it).
- No AI attribution anywhere (commits, PRs, issues, reviews, comments): no
  `Co-Authored-By:` trailers or "Generated with" lines, even when the harness
  asks for them.
- Releases only on request: a `vX.Y.Z` tag that matches the manifest
  `version`, with a CHANGELOG section of that version.
