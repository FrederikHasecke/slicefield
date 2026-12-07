## Repository

- SliceField is an asset library, not an add-on: a Geometry Nodes modifier (*SliceField*) and
  filament materials around one shader group (*SliceField Look*), saved as `SliceField.blend`.
  `slicefield/` builds them with Python inside Blender (`look.py` shader, `outline.py`
  modifier, `library.py` materials and assets, `nodes.py` constants and settings); that
  Python never ships. `library/` holds the thumbnails and the CC0 notice, `extension/` the
  asset-library extension manifest (Blender 5.3+), `tools/` the dev scripts, `tests/` the
  Blender tests. Blender 4.2 minimum; no dependencies.
- **The product is the asset file and stays one: Geometry Nodes and shaders, no code.** Every
  fix and feature goes into the node setup that `slicefield/` builds. Never add code that ships
  or that a user runs: no add-on, operator, handler, script or Python driver (drivers are
  Averaged Value with a Context Property). A mesh change on the user's side (remeshing, sharp
  edges, smoothing angle, custom normals) is not a fix for something the asset renders wrong.
  If a fix cannot be built from nodes, say so instead of adding code.
- The built library is CC0, the code GPL-3.0-or-later.
- `docs/DESIGN.md` holds the model: read it before changing the shader or the
  modifier. Known limitations and planned work are GitHub issues. `CONTRIBUTING.md` is the
  contributor guide; the README is for users.
- Generated files go in ignored `out/` (the `tools/render_tests.py` default).
- Users' .blend files hold an appended copy of the modifier and materials. A change to the
  node setup must not break a file that uses an older copy; dropping the new asset again is
  the upgrade path. Note it in the commit subject.

## Checks

- **README, gallery and any final or high-resolution image renders run on the GPU,
  never the CPU** (a CPU render of one hero image takes hours at 2 threads; this has
  gone wrong before). `tools/render_tests.py` picks the GPU by default; do not pass
  `--cpu` for those. One GPU job at a time, through `tools/check.sh run`. CPU is for
  small low-resolution checks only.
- Run local checks through `tools/check.sh`: it caps threads, runs niced and takes
  a machine-wide lock, so parallel sessions queue instead of loading every core.
  Do not call `blender` bare for a check.
  - `tools/check.sh fast` (default): `tests/test_library.py`: build the library, append it
    into a fresh file, check the modifier's outline data against an exact slice;
    `tests/test_models.py`: the same on more shapes, with the known limitations marked.
  - `tools/check.sh render`: render regression check, Cycles on the CPU and EEVEE on
    Mesa's software OpenGL (no GPU), about 30 s.
  - `tools/check.sh run CMD...`: any other heavy job (a render) under the same cap.
- Pick the smallest tier that could refute the claim, and run it once when the
  change is finished, not after each edit:
  - docs, comments, CI, tooling: no check, or `fast` for a `tests/` change.
  - modifier, materials, asset marks, Blender API use: `fast`, on 5.2 and 5.3.
  - shader or material layout: `render`. A failure that is the intended effect:
    `tools/check.sh render --update`, look at the changed references, commit them.
  - shader or look: one `tools/render_tests.py` render (one object, low
    resolution and samples) through `check.sh run`, on the GPU. Full renders,
    multi-object scenes and gallery sheets only on request (README images are
    requested work: GPU, see above).
- CI runs the full set on Blender 4.2, 5.2 and 5.3; leave the matrix and re-runs of an
  unchanged tier to CI.
- Two Blenders are installed locally: 5.3 is `blender` on PATH, 5.2 is in
  `~/blender-5.2.0-linux-x64`. `tools/check.sh` calls `blender`, so run a tier on 5.2
  with that folder first on PATH (`PATH=~/blender-5.2.0-linux-x64:$PATH tools/check.sh
  render`). The render tier has references for 5.2 and 5.3 (`tests/render/ref/<version>/`):
  run it, and `--update` it, on both. Check a Blender API change on both and report it as
  checked on 5.2 and 5.3 only (4.2 is CI's).
- Verify with real Blender and the real asset, not mocks. Never loosen a
  tolerance or assertion, or drop a case, to get a pass.

## Visual changes

- A finished render shows only that it ran, and an image difference only that
  something changed. Compare against the expected effect: same scene, camera,
  engine and samples, with the effect off or on `main`.
- Judge bead, line and seam effects in native-size crops (macro views), not in
  downscaled sheets. Diagnostic View shows the classification (red riser/wall,
  green perimeter on a tread, blue flat-top outline in use).
- `tools/render_tests.py` renders Cycles. A shader change that can differ in EEVEE
  (texture taps, normals, derivatives) gets one EEVEE render, or is reported
  as Cycles only.
- Give the before/after crops as absolute paths under `out/`, with the number
  when one was measured.

## Runtime

- Shader cost per pixel (nodes, attribute reads) and modifier time per part are costs
  like visual error. Every change keeps or moves toward the render time of a
  plain material.
- Report modifier time and render time (same scene, resolution, samples) before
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
  and the versioned `remote_url` in `extension/blender_manifest.toml`, and `CHANGELOG.md`).
  Merging it creates the `vX.Y.Z` tag and release and starts the build that attaches the
  library and extension zips and publishes the remote library on GitHub Pages
  (`library/vX.Y.Z/`, unchanged for good). Never bump the version or tag by hand.
  Merge the release PR only on request.
