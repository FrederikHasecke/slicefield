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
        lay, atlas, index = core.build_fields(P, tri, h=0.2)
        assert lay["nl"] == math.ceil((1.2 + core.Z_EPS) / 0.2) + 1
        assert lay["blocks"] > 0
        assert atlas.shape == (lay["ah"], lay["aw"], core.ATLAS_CH)  # four blocks per texel
        assert (lay["iw"], lay["ih"]) == index.shape[::-1]
        assert atlas.dtype == np.float32 and index.dtype == np.float32
        assert atlas.min() >= 0 and atlas.max() <= core.CLAMP

    def test_index_points_at_every_block_once(self, core):
        P, tri = two_boxes()
        lay, _, index = core.build_fields(P, tri, h=0.2)
        slots = index[index >= 0].astype(int)
        assert len(slots) == lay["blocks"]
        assert sorted(slots) == list(range(lay["blocks"]))

    def test_finer_layers_mean_more_layers(self, core):
        P, tri = two_boxes()
        assert (core.build_fields(P, tri, h=0.12)[0]["nl"]
                > core.build_fields(P, tri, h=0.2)[0]["nl"])


@pytest.fixture(scope="module")
def fields(core):
    P, tri = two_boxes()
    return core.build_fields(P, tri, h=0.2)


class TestLookup:
    def test_distance_to_plate_edge(self, core, fields):
        lay, atlas, index = fields
        rng = np.random.default_rng(7)
        x, y = rng.uniform(-9.9, 9.9, 2000), rng.uniform(-7.9, 7.9, 2000)
        j = np.full(x.shape, 5)  # top tread layer of the 1.2 mm plate
        d, du, dv = core.lookup(lay, atlas, index, j, x, y)
        exact = np.minimum(np.minimum(10 - np.abs(x), 8 - np.abs(y)), core.CLAMP)
        assert not np.isnan(d).any()
        near = exact < core.CLAMP - core.TEXEL  # the clamp knee is allowed to blur
        assert np.abs(d - exact)[near].max() < 0.25 * core.TEXEL

    def test_gradient_points_inward(self, core, fields):
        lay, atlas, index = fields
        y = np.linspace(-5, 5, 50)
        x = np.full_like(y, 9.5)
        _, du, dv = core.lookup(lay, atlas, index, np.full(y.shape, 5), x, y)
        # at the +x edge distance grows toward -x
        assert np.all(du < 0) and np.abs(dv).max() < 0.05 * np.abs(du).min()

    def test_miss_is_nan(self, core, fields):
        lay, atlas, index = fields
        x, y = np.array([50.0]), np.array([0.0])  # between the two parts: no block marked
        d, du, dv = core.lookup(lay, atlas, index, np.array([5]), x, y)
        assert np.isnan(d).all() and np.isnan(du).all() and np.isnan(dv).all()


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
