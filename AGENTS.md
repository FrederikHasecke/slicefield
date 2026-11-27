## Repository

- `fdm_slicefield/` is the extension: `core.py` (slicing, fields, material),
  `__init__.py` (N-panel, operators). `tools/` holds the dev scripts, `tests/` the
  Blender-free pytest suite for `core.py`. Blender
  4.2 minimum (cp311 up to 4.5, cp313 for 5.x); shapely is bundled, NumPy comes
  with Blender. No other runtime dependencies.
- `docs/DESIGN.md` holds the model: read it before changing the shader or the
  fields. Known limitations and planned work are GitHub issues, not README
  sections. `CONTRIBUTING.md` is the contributor guide (setup, checks, Diagnostic
  View, FDM Phong modifier); the README is for users.
- Generated files go in ignored `out/` (the `tools/render_tests.py` default).
- Saved .blend files carry the `fdm_sf` properties, the shared settings node
  group and packed field textures. A change to what they store must not break
  opening an older file; slicing again is the upgrade path, no converters
  unless asked. Note it in the CHANGELOG.

## Checks

- **README, gallery and any final or high-resolution image renders run on the GPU,
  never the CPU** (a CPU render of one hero image takes hours at 2 threads; this has
  gone wrong before). `tools/render_tests.py` picks the GPU by default; do not pass
  `--cpu` for those. One GPU job at a time, through `tools/check.sh run`. CPU is for
  small low-resolution checks only.
- Once per checkout: `python3 tools/wheels.py download`, then
  `python3 tools/wheels.py vendor --python 3.13`. A git worktree has no `.vendor/`:
  link the main checkout's instead,
  `ln -s "$(git rev-parse --path-format=absolute --git-common-dir)/../.vendor" .vendor`.
- Run local checks through `tools/check.sh`: it caps threads, runs niced and takes
  a machine-wide lock, so parallel sessions queue instead of loading every core.
  Do not call `blender` or `pytest` bare for a check, and never add pytest-xdist or
  thread counts scaled from the core count. (`SF_PYTHON=<venv python>` selects the
  interpreter; the vendored shapely is cp313, so use a venv on another Python with
  numpy, shapely and pytest.)
  - `tools/check.sh core`: pytest, field maths without Blender.
  - `tools/check.sh fast` (default): `core` plus `--check` in Blender.
  - `tools/check.sh addon`: `fast` plus manifest validation and `test_addon.py`.
  - `tools/check.sh render`: render regression check, Cycles on the CPU and EEVEE on
    Mesa's software OpenGL (no GPU), about 30 s.
  - `tools/check.sh ui`: `test_addon_ui.py`, disabling the extension and quitting Blender
    mid-slice and mid-bake with the real modal operators. Needs a desktop session: it opens
    Blender windows (Mesa's software OpenGL, no GPU). Not run in CI.
  - `tools/check.sh run CMD...`: any other heavy job (a render) under the same cap.
- Pick the smallest tier that could refute the claim, and run it once when the
  change is finished, not after each edit:
  - docs, comments, CI, tooling: no check, or `core` for a `tests/` change.
  - `core.py` field maths: `core` while iterating, `fast` at the end.
  - Blender API use (`__init__.py`, nodes, materials, images, packing): `addon` once.
  - modal operators, timers, `register`/`unregister`, the bake's second Blender: `ui` once,
    on 5.2 and 5.3 (CI cannot run it).
  - shader, material or field layout: `render`. A failure that is the intended effect:
    `tools/check.sh render --update`, look at the changed references, commit them.
  - shader or look: one `tools/render_tests.py` render (one object, low
    resolution and samples) through `check.sh run`, on the GPU. Full renders,
    multi-object scenes and gallery sheets only on request (README images are
    requested work: GPU, see above).
- CI runs the full set on Blender 4.2, 5.2 and 5.3; leave the matrix, the manifest wheel
  list (`tools/wheels.py download` rewrites it; CI fails when the committed one
  differs) and re-runs of an unchanged tier to CI.
- Two Blenders are installed locally: 5.3 is `blender` on PATH, 5.2 is in
  `~/blender-5.2.0-linux-x64`. `tools/check.sh` calls `blender`, so run a tier on 5.2
  with that folder first on PATH (`PATH=~/blender-5.2.0-linux-x64:$PATH tools/check.sh
  render`). The render tier needs 5.2, the only version with references. Check a
  Blender API change on both and report it as checked on 5.2 and 5.3 only (4.2 is CI's).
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
- Docs describe current behaviour in `README.md`, `CONTRIBUTING.md` and
  `docs/DESIGN.md`; new pages only on request. Fixing a known limitation closes
  its issue.
- `CHANGELOG.md` is generated by release-please from commit subjects: do not edit it. A
  user-visible change goes in the subject of a `feat:`/`fix:` commit, with any `.blend`
  compatibility note: only subjects reach the changelog, a commit body does not.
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
- Commits are Conventional Commits, `type(scope): subject`: `feat` = minor, `fix` and
  `perf` = patch, `type!:` or a `BREAKING CHANGE:` footer = major (also below 1.0). `docs`, `test`, `refactor`, `build`, `ci`, `chore`
  and `style` do not release. Any other subject is never released; CI rejects it on PRs.
- Releases: release-please keeps a `chore: release X.Y.Z` PR open on `main` (version bump
  in the manifest and `CHANGELOG.md`). Merging it creates the `vX.Y.Z` tag and release and
  starts the build that attaches the zips. Never bump the manifest version or tag by hand.
  Merge the release PR only on request.
