"""Field maths of core.py, no Blender needed: pytest"""
import itertools
import math

import numpy as np
import pytest

BOX_FACES = np.array([(0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4),
                      (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5)])


def box(x0, y0, x1, y1, z0, z1):
    corners = np.array(list(itertools.product([x0, x1], [y0, y1], [z0, z1])), float)
    return corners, BOX_FACES


def two_boxes():
    """A 20 x 16 x 1.2 mm plate and a 4 mm cube 100 mm away."""
    c1, f1 = box(-10, -8, 10, 8, 0, 1.2)
    c2, f2 = box(90, -2, 94, 2, 0, 1.2)
    return np.vstack([c1, c2]), np.vstack([f1, f2 + 8])


def test_self_check(core):
    core.self_check()


class TestBuildFields:
    def test_layout(self, core):
        P, tri = two_boxes()
        lay, atlas, index, _ = core.build_fields(P, tri, h=0.2)
        assert lay["nl"] == math.ceil((1.2 + core.Z_EPS) / 0.2) + 1
        assert lay["blocks"] > 0
        assert atlas.shape == (lay["ah"], lay["aw"], core.ATLAS_CH)  # four blocks per texel
        assert (lay["iw"], lay["ih"]) == index.shape[::-1]
        assert atlas.dtype == np.float32 and index.dtype == np.float32
        assert atlas.min() >= 0 and atlas.max() <= core.CLAMP

    def test_index_points_at_every_block_once(self, core):
        P, tri = two_boxes()
        lay, _, index, _ = core.build_fields(P, tri, h=0.2)
        slots = index[index >= 0].astype(int)
        assert len(slots) == lay["blocks"]
        assert sorted(slots) == list(range(lay["blocks"]))

    def test_finer_layers_mean_more_layers(self, core):
        P, tri = two_boxes()
        assert (core.build_fields(P, tri, h=0.12)[0]["nl"]
                > core.build_fields(P, tri, h=0.2)[0]["nl"])

    def test_steps_match_build_fields(self, core, monkeypatch):
        """The add-on runs fields_steps between UI events: small steps, rising progress
        ending at 1, and the same fields however a layer's blocks are split."""
        P, tri = two_boxes()
        want = core.build_fields(P, tri, h=0.2, seam="REAR")
        monkeypatch.setattr(core, "FIELD_CHUNK", 1)
        steps, fs = core.fields_steps(P, tri, h=0.2, seam="REAR"), []
        while True:
            try:
                fs.append(next(steps))
            except StopIteration as done:
                got = done.value
                break
        assert len(fs) > got[0]["nl"] and fs == sorted(fs) and fs[-1] == pytest.approx(1)
        assert got[0] == want[0]
        for a, b in zip(got[1:], want[1:]):
            np.testing.assert_array_equal(a, b)


@pytest.fixture(scope="module")
def fields(core):
    P, tri = two_boxes()
    return core.build_fields(P, tri, h=0.2)


class TestLookup:
    def test_distance_to_plate_edge(self, core, fields):
        lay, atlas, index, _ = fields
        rng = np.random.default_rng(7)
        x, y = rng.uniform(-9.9, 9.9, 2000), rng.uniform(-7.9, 7.9, 2000)
        j = np.full(x.shape, 5)  # top tread layer of the 1.2 mm plate
        d, du, dv = core.lookup(lay, atlas, index, j, x, y)
        exact = np.minimum(np.minimum(10 - np.abs(x), 8 - np.abs(y)), core.CLAMP)
        assert not np.isnan(d).any()
        near = exact < core.CLAMP - core.TEXEL  # the clamp knee is allowed to blur
        assert np.abs(d - exact)[near].max() < 0.25 * core.TEXEL

    def test_gradient_points_inward(self, core, fields):
        lay, atlas, index, _ = fields
        y = np.linspace(-5, 5, 50)
        x = np.full_like(y, 9.5)
        _, du, dv = core.lookup(lay, atlas, index, np.full(y.shape, 5), x, y)
        # at the +x edge distance grows toward -x
        assert np.all(du < 0) and np.abs(dv).max() < 0.05 * np.abs(du).min()

    def test_miss_is_nan(self, core, fields):
        lay, atlas, index, _ = fields
        x, y = np.array([50.0]), np.array([0.0])  # between the two parts: no block marked
        d, du, dv = core.lookup(lay, atlas, index, np.array([5]), x, y)
        assert np.isnan(d).all() and np.isnan(du).all() and np.isnan(dv).all()


def cylinder(r=5.0, height=2.0, n=64):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ring = np.c_[r * np.cos(a), r * np.sin(a)]
    P = np.vstack([np.c_[ring, np.zeros(n)], np.c_[ring, np.full(n, height)],
                   [[0, 0, 0], [0, 0, height]]])
    t = []
    for i in range(n):
        k = (i + 1) % n
        t += [(i, k, n + k), (i, n + k, n + i), (2 * n, k, i), (2 * n + 1, n + i, n + k)]
    return P, np.array(t)


def printed(core, lay, height):
    """Layers whose slicing plane cuts a part of this height."""
    return [j for j in range(lay["nl"]) if (j + 0.5) * lay["h"] - core.Z_EPS < height]


def stored_seams(core, lay, seam, j):
    """Seam points of layer j, decoded from the texture."""
    bs = core.BLOCK * lay["texel"]
    r0, c0 = (j // lay["lx"]) * lay["nby"], (j % lay["lx"]) * lay["nbx"]
    sub = seam[r0:r0 + lay["nby"], c0:c0 + lay["nbx"]]
    pts = set()
    for k in (0, 2):
        by, bx = np.nonzero(sub[..., k] < core.SEAM_NONE)
        for a, b in zip(by, bx):
            pts.add((round(lay["x0"] + (b + 0.5) * bs + sub[a, b, k], 3),
                     round(lay["y0"] + (a + 0.5) * bs + sub[a, b, k + 1], 3)))
    return sorted(pts)


class TestSeam:
    def test_layout(self, core, fields):
        lay, _, index, seam = fields
        assert seam.shape == index.shape + (4,) and seam.dtype == np.float32

    def test_rear_is_back_of_each_loop(self, core):
        P, tri = two_boxes()
        lay, _, _, seam = core.build_fields(P, tri, h=0.2, seam="REAR")
        for j in printed(core, lay, 1.2):
            assert stored_seams(core, lay, seam, j) == [(0.0, 8.0), (92.0, 2.0)], j

    def test_aligned_stays_in_a_corner(self, core):
        P, tri = two_boxes()
        lay, _, _, seam = core.build_fields(P, tri, h=0.2, seam="ALIGNED")
        first = stored_seams(core, lay, seam, 0)
        assert len(first) == 2 and all(abs(x) in (10, 90, 94) and abs(y) in (8, 2) for x, y in first)
        for j in printed(core, lay, 1.2):
            assert stored_seams(core, lay, seam, j) == first, j

    def test_aligned_follows_a_round_wall(self, core):
        P, tri = cylinder()
        lay, _, _, seam = core.build_fields(P, tri, h=0.2, seam="ALIGNED")
        pts = [stored_seams(core, lay, seam, j) for j in printed(core, lay, 2.0)]
        assert all(len(p) == 1 for p in pts) and len(set(map(tuple, pts))) == 1
        x, y = pts[0][0]
        assert abs(np.hypot(x, y) - 5.0) < 0.01 and y > 4.9  # no corner: starts at the rear

    def test_random_moves_and_stays_on_the_wall(self, core):
        P, tri = cylinder()
        lay, _, _, seam = core.build_fields(P, tri, h=0.2, seam="RANDOM")
        pts = [stored_seams(core, lay, seam, j)[0] for j in printed(core, lay, 2.0)]
        assert len(set(pts)) == len(pts)
        assert all(abs(np.hypot(x, y) - 5.0) < 0.01 for x, y in pts)

    def test_lookup_finds_the_seam(self, core):
        P, tri = cylinder()
        lay, _, _, seam = core.build_fields(P, tri, h=0.2, seam="REAR")
        a = np.linspace(-0.2, 0.2, 41) + np.pi / 2  # around the rear seam (0, 5)
        x, y = 5 * np.cos(a), 5 * np.sin(a)
        d = core.seam_lookup(lay, seam, np.full(a.shape, 3), x, y)
        assert np.allclose(d, np.hypot(x, y - 5.0), atol=1e-3)
        far = core.seam_lookup(lay, seam, np.array([3]), np.array([0.0]), np.array([-5.0]))
        assert far[0] > 100  # no seam stored near the front

    def test_none_stores_no_seam(self, core):
        P, tri = two_boxes()
        _, _, _, seam = core.build_fields(P, tri, h=0.2, seam="NONE")
        assert (seam == core.SEAM_NONE).all()

    def test_unknown_mode(self, core):
        P, tri = two_boxes()
        with pytest.raises(ValueError):
            core.build_fields(P, tri, seam="NEAREST")


class TestPhong:
    CORNERS = np.array([[[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]])

    def test_corners_stay_put(self, core):
        w, _ = core.bary_grid(4)
        pts = core.phong_points(self.CORNERS, self.CORNERS, w)[0]
        assert np.allclose(pts[[0, 4, 14]], self.CORNERS[0])

    def test_bulges_toward_sphere(self, core):
        w, _ = core.bary_grid(4)
        pts = core.phong_points(self.CORNERS, self.CORNERS, w)[0]
        flat = np.linalg.norm(w @ self.CORNERS[0], axis=1)
        assert np.all(np.abs(np.linalg.norm(pts, axis=1) - 1) <= np.abs(flat - 1) + 1e-9)

    def test_flat_normals_leave_triangle_flat(self, core):
        V = np.array([[[0, 0, 0], [2.0, 0, 0], [0, 2.0, 0]]])
        N = np.tile([0.0, 0.0, 1.0], (1, 3, 1))
        w, _ = core.bary_grid(3)
        assert np.allclose(core.phong_points(V, N, w)[0], w @ V[0])

    @pytest.mark.parametrize("n", [1, 2, 5])
    def test_bary_grid(self, core, n):
        w, t = core.bary_grid(n)
        assert len(w) == (n + 1) * (n + 2) // 2 and len(t) == n * n
        assert np.allclose(w.sum(1), 1) and w.min() >= 0
