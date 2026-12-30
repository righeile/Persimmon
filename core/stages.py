"""Two photographs of one drawing: did the correction land?

PLAN.md section 9. A drawing on paper is flat, so two photographs of it are one
homography apart. `line_up` finds that map in the drawing itself, or takes it
from spots clicked in both. `changes` then looks along every line of the first
picture for the stroke in the second: still there, drawn again somewhere else,
or gone. Nothing is marked twice.

Both refuse. Two different drawings agree in a few places by luck, and paper
that curled between the photographs moves lines nobody touched, so a change is
reported only when it is larger than what the two photographs disagree by where
nothing changed.
"""
from __future__ import annotations

import functools

import cv2
import numpy as np

from core import checks as C
from core import consensus as K
from core import figure as F
from core import vp as V

SIDE = 1600         # px: longer pictures are compared at this size
# How much two pictures must agree in before they are taken for one drawing. 216
# pairs of different drawings got to 27 places, a tenth of the matches tried.
# Photographs of one drawing had 41 to 858 and never less than 0.45 of them, and
# with a third of another painting laid over the second one 84 and 0.19.
PLACES, SHARE = 30, 0.2
REACH = 120         # px: how far to the side of a line its new stroke is looked for
FAINT = 0.2         # of its strength: a second picture that keeps less shows another drawing


def _grey(im):
    """The picture in grey, no longer than SIDE, and how far it was shrunk."""
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) if im.ndim == 3 else im
    z = min(1.0, SIDE / max(g.shape))
    return (g if z == 1 else cv2.resize(g, None, fx=z, fy=z, interpolation=cv2.INTER_AREA)), z


def _even(g):
    return cv2.createCLAHE(3.0, (8, 8)).apply(g)


def _features(im):
    g, z = _grey(im)
    k, d = cv2.SIFT_create(3000, contrastThreshold=0.02).detectAndCompute(_even(g), None)
    if d is None:
        return np.empty((0, 2)), np.empty((0, 128), np.float32), z
    d = np.sqrt(d / np.maximum(d.sum(1, keepdims=True), 1e-9))
    return (np.array([q.pt for q in k]) + 0.5) / z - 0.5, d, z


def _pick(S, ratio):
    """Each other's best match, and clearly better than the next: rows (i, j)."""
    r, j = np.arange(len(S)), S.argmax(1)
    best = S[r, j]
    T = S.copy()
    T[r, j] = -1
    far = lambda s: np.sqrt(np.maximum(2 - 2 * s, 0))
    ok = (best > 0) & (far(best) < ratio * far(T.max(1))) & (S.argmax(0)[j] == r)
    return np.c_[r[ok], j[ok]]


def _upright(H, w, h):
    """Whether H shows the frame w x h as a camera can: whole, and not mirrored."""
    c = np.array([[0, 0], [w, 0], [w, h], [0, h]], float)
    z = np.c_[c, np.ones(4)] @ H[2]
    if (z * z[0] <= 0).any():
        return False
    q = F.transfer(c, H)
    a, b = np.roll(q, -1, 0) - q, np.roll(q, -2, 0) - np.roll(q, -1, 0)
    return bool((a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0] > 0).all())


def line_up(first, second, pairs=None):
    """Where each point of the first picture lies in the second, as a homography.

    `pairs` are spots clicked in both, [x1, y1, x2, y2] each. Four start the
    search where the pictures do not line up by themselves. Where the pictures
    have nothing in common to search in, as a drawing and the photograph it was
    drawn from, the clicks alone decide, and that takes eight (PLAN section 9).
    """
    pairs = np.asarray([] if pairs is None else pairs, float).reshape(-1, 4)
    (p, d, _), (q, e, z) = _features(first), _features(second)
    h, w = first.shape[:2]
    diag, tol = float(np.hypot(*second.shape[:2])), 3.0 / z
    S = d @ e.T
    H, m, ok = None, np.empty((0, 2), int), np.zeros(0, bool)
    enough = min(S.shape) >= 8
    if len(pairs) >= 4:
        H = F.homography(pairs[:, :2], pairs[:, 2:])
    elif enough:
        m = _pick(S, 0.8)
        if len(m) >= 8:
            H = cv2.findHomography(p[m[:, 0]], q[m[:, 1]], cv2.USAC_MAGSAC, tol,
                                   maxIters=20000, confidence=0.9999)[0]
    # then again among the features that lie near each other under that map:
    # far more of them match when they need not be told from the whole picture's
    for reach in (0.02, 0.01):
        if H is None or not enough:
            break
        t = F.transfer(p, H)
        near = ((t[:, None] - q[None]) ** 2).sum(-1) <= (reach * diag) ** 2
        m = _pick(np.where(near, S, -1), 0.9)
        if len(m) < 8:
            H = None
            break
        H, ok = cv2.findHomography(p[m[:, 0]], q[m[:, 1]], cv2.USAC_MAGSAC, tol,
                                   maxIters=5000, confidence=0.9999)
    ok = np.zeros(len(m), bool) if H is None else ok.ravel().astype(bool)
    n = len(np.unique(np.round(p[m[ok, 0]]), axis=0))
    cond = {"places": n, "share": round(float(ok.mean()), 2) if len(ok) else 0.0}
    if H is not None and n >= PLACES and ok.mean() >= SHARE and _upright(H, w, h):
        miss = np.hypot(*(F.transfer(p[m[ok, 0]], H) - q[m[ok, 1]]).T)
        return C.readout((H / H[2, 2]).tolist(), "ok", **cond, typical_miss_px=round(float(np.median(miss)), 2))
    if len(pairs):
        r = C.register_stages(pairs[:, :2], pairs[:, 2:])
        r["conditioning"].update(cond)
        if r["value"] is not None and not _upright(np.array(r["value"]), w, h):
            return C.undetermined("no camera sees one picture as the other with those spots where they are: "
                                  "one of them is on the wrong place", **r["conditioning"])
        return r
    return C.undetermined(
        f"the two pictures agree in {n} place{'' if n == 1 else 's'}, and two different drawings do "
        f"that by luck: {PLACES} are needed", **cond)


def odd_spot(pairs):
    """The spot clicked in both pictures that fits the others least: the one
    without which they agree best, and how far it lies from where they put it,
    in the first picture's pixels.

    Not the one furthest from the others' fit: a bad click drags the fit, and a
    corner swings most on it. Of 8 spots with one 20 px off that names the right
    one in 70 of 100, this in 96.
    """
    p, q = np.hsplit(np.asarray(pairs, float).reshape(-1, 4), 2)
    if len(p) < 8:
        return C.undetermined(f"{len(p)} spots; 8 are needed to tell which of them is off", n_points=len(p))
    def without(i):
        off = np.hypot(*(F.transfer(q, F.homography(np.delete(q, i, 0), np.delete(p, i, 0))) - p).T)
        return float(np.sqrt((np.delete(off, i) ** 2).mean())), i, float(off[i])
    rest, i, off = min(without(i) for i in range(len(p)))
    return C.readout({"spot": i, "off_px": round(off, 1)}, "ok", n_points=len(p), others_agree_px=round(rest, 1))


@functools.lru_cache(8)
def _fan(R, n):
    """Every straight line across a strip 2R + 1 wide and n samples long, as
    places in the flattened strip: [where it starts, where it ends, sample]."""
    o, u = np.arange(-R, R + 1), np.linspace(0, 1, n)
    v = o[:, None, None] * (1 - u) + o[None, :, None] * u + R
    return np.rint(v).astype(np.int32) * n + np.arange(n)


def _slopes(G, seg, R):
    """The mean slope of G across each line near `seg`, by how many px to the
    side its two ends lie: [i, j] is the line from i - R beside the first end to
    j - R beside the second."""
    a, b = seg[:2], seg[2:]
    L = max(float(np.hypot(*(b - a))), 1e-9)
    N = np.array([a[1] - b[1], b[0] - a[0]]) / L
    n = int(np.clip(L / 2, 24, 120))
    u, v = np.linspace(0.03, 0.97, n)[None, :, None], np.arange(-R - 1, R + 2)[:, None, None]
    P = (a + u * (b - a) + v * N).astype(np.float32)
    S = cv2.remap(G, P[..., 0], P[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return ((S[2:] - S[:-2]) / 2).ravel()[_fan(R, n)].mean(-1), N


def _peak(M, at, r):
    """The highest place of M within r of `at`, and its value."""
    lo = [max(0, c - r) for c in at]
    W = M[lo[0]:at[0] + r + 1, lo[1]:at[1] + r + 1]
    i, j = np.unravel_index(W.argmax(), W.shape)
    return (int(lo[0] + i), int(lo[1] + j)), float(W[i, j])


def _own(M, R, near):
    """Whose edge a line is: (way up, place, strength). A stroke has two, and
    the same one is looked for in both pictures."""
    o = np.abs(np.arange(-R, R + 1))
    w = np.maximum(1 - np.maximum(o[:, None], o[None]) / (2.0 * near), 0)     # a nearer one is likelier meant
    up = 1 if (M * w).max() >= (-M * w).max() else -1
    at, _ = _peak(M * w * up, (R, R), near)
    return up, at, float(M[at] * up)


def _bow(ends, norms, d, frame):
    """The smooth shift between the two pictures that the lines nobody touched
    show, as a function (points, normals) -> px, and what each is left with.

    Paper bows and lenses bend, by a few px that no homography takes out. Each
    line sees the shift across itself only, so a quadratic field is fitted to
    all of them, and the few that did move are weighted out.
    """
    def terms(p, n):
        x, y = (np.asarray(p, float) / np.max(frame) - 0.5).T
        f = np.c_[np.ones(len(x)), x, y, x * x, x * y, y * y]
        return np.hstack([f * n[:, :1], f * n[:, 1:]])
    X, w = terms(ends, norms), np.ones(len(d))
    for _ in range(8):
        c = np.linalg.lstsq(np.vstack([X * w[:, None], 0.3 * np.eye(12)]), np.r_[d * w, np.zeros(12)], rcond=None)[0]
        r = d - X @ c
        w = np.maximum(1 - (r / (4 * max(np.median(np.abs(r)), 0.7))) ** 2, 0)
    return lambda p, n: terms(p, n) @ c, r


def _round(q):
    return None if q is None else [round(float(x), 2) for x in q]


def _laid(first, second, H):
    """Both pictures in the first one's frame, grey, evened out and at one size:
    (first, second, first px -> frame px, frame px -> second px)."""
    g, z = _grey(first)
    half = lambda s: np.array([[s, 0, (s - 1) / 2], [0, s, (s - 1) / 2], [0, 0, 1.0]])
    M = np.asarray(H, float) @ np.linalg.inv(half(z))
    b = cv2.cvtColor(second, cv2.COLOR_BGR2GRAY) if second.ndim == 3 else second
    # a photograph much larger than the frame is shrunk first, or its fine lines
    # fall between the samples
    c = np.array([[0, 0], [1, 0], [0, 1.0]]) + [g.shape[1] / 2, g.shape[0] / 2]
    c = F.transfer(c, M)
    s = min(1.0, 1 / max(np.sqrt(abs(np.linalg.det(c[1:] - c[0]))), 1e-6))
    if s < 0.8:
        b = cv2.resize(b, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        B = half(s) @ M
    else:
        B = M
    b = cv2.warpPerspective(b, B, g.shape[::-1], flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                            borderMode=cv2.BORDER_REPLICATE)
    soft = lambda x: cv2.GaussianBlur(_even(x), (0, 0), 1.2).astype(np.float32)
    return soft(g), soft(b), half(z), M


def changes(first, second, H, lines, to):
    """What became of each line of the first picture: `lines` are segments in it
    and `to` the point each should run to, homogeneous.

    The two pictures are laid over each other and the slope across every
    straight line near the marked one is read in both. The old stroke is gone
    when less than half of it is left, a new one has come where the second
    picture has an edge the first has not, and only both together are a line
    drawn again. Eighty lines of the first picture's own, most of which nobody
    touched, say how much fainter the second shows a line and how far off the
    two photographs lie where nothing changed.

    One row a line: `state`, `was_px` and `now_px` (how far its ends are from
    where they should be, then and now), `now`, where it lies in the second
    picture as laid over the first, and `corrected`, where it has yet to go. The
    states: drawn again and "right" (within a hand mark), "closer", "further" or
    "as_far"; "beside", a new one runs right and the old one still shows;
    "same"; "gone", with no new one found; and "faint", "far" and "outside",
    which could not be followed.
    """
    A, B, Z, M = _laid(first, second, H)
    h, w = A.shape
    z = Z[0, 0]
    mark = K._mark_px((w, h))[0]

    def seen(q):                        # both ends of it are in the second picture
        p = F.transfer(q.reshape(2, 2), M)
        return bool(((p >= 0) & (p <= [second.shape[1] - 1, second.shape[0] - 1])).all())

    own = V.lines(_grey(first)[0], join=0)[0]
    own = [q for q in own[np.argsort(-V._len(own))] if seen(q)][:80]
    cond = {"witnesses": len(own)}
    if len(own) < 8:
        return C.undetermined(f"{len(own)} other lines lie in both pictures, and 8 are needed to say how far "
                              "off the two photographs are where nothing changed", **cond)
    tell, ends, norms = [], [], []
    for q in own:
        # by its whole surroundings: the nearest strong edge may be a neighbour
        (Ma, N), Mb = _slopes(A, q, 24), _slopes(B, q, 24)[0]
        fit = cv2.matchTemplate(Mb.astype(np.float32), Ma[10:-10, 10:-10].astype(np.float32), cv2.TM_CCOEFF_NORMED)
        d = np.array(np.unravel_index(fit.argmax(), fit.shape)) - 10
        up, at, a = _own(Ma, 24, 3)
        tell.append((a, _peak(Mb * up, (at[0] + d[0], at[1] + d[1]), 2)[1], *d))
        ends += [q[:2], q[2:]]
        norms += [N, N]
    a, b, *d = np.array(tell, float).T
    typ, fade = float(np.median(a)), float(np.median(b / np.maximum(a, 1e-6)))
    bow, rest = _bow(np.array(ends), np.array(norms), np.stack(d, 1).ravel(), (w, h))
    t = float(max(1.5, np.percentile(np.abs(rest).reshape(-1, 2).max(1), 80)))
    cond.update(disagree_px=round(t / z, 1), fainter=round(fade, 2), mark_accuracy_px=round(mark / z, 1))
    if fade < FAINT:
        return C.undetermined("hardly any of the drawing's other lines are found again in the second picture, "
                              "so what became of these cannot be told", **cond)
    if t > mark / 2:
        return C.undetermined(f"the two photographs disagree by {t / z:.0f} px where nothing changed, and a hand mark "
                              f"is worth {mark / z:.0f}: photograph the drawing flat and straight on", **cond)
    k = int(np.ceil(t)) + 1
    wide = np.ones((2 * k + 1, 2 * k + 1), np.uint8)

    def follow(q, v):
        r = {"state": "outside", "was_px": None, "now_px": None, "now": None, "corrected": None}
        c = K._clip(q[None], first.shape[1], first.shape[0])[0]
        if not len(c):
            return r
        q = np.asarray(c[0], float)
        was = float(np.max(K._move_px(q, v)[0]))
        r["was_px"] = round(was, 1)
        if was > mark / z:
            r["corrected"] = _round(K.rectify(q, v)[0])
        f = F.transfer(q.reshape(2, 2), Z)
        if not seen(f):
            return r
        # ponytail: a line this far off is not followed, for its strip grows by
        # the square. Read it at half the size if anybody ever needs it.
        if was * z + mark > REACH:
            r["state"] = "far"
            return r
        # twice its correction, for a line may be turned about one of its ends,
        # and four marks at least: with two, right lines that had been drawn again
        # three off were called right or gone in 37 pairs of 42, with four in 7
        R = int(min(REACH, max(4 * mark, 2 * was * z + mark)))
        Ma, N = _slopes(A, f.ravel(), R)
        up, at, a0 = _own(Ma, R, max(3, int(mark / 2)))
        if a0 < 0.3 * typ:
            r["state"] = "faint"
            return r
        # where the first picture's strokes would lie if nobody had touched them
        lag = bow(f, np.array([N, N]))
        i, j = np.clip(np.rint(lag), -R, R).astype(int)
        Ma = cv2.warpAffine((Ma * up).astype(np.float32), np.float32([[1, 0, j], [0, 1, i]]), Ma.shape[::-1],
                            borderMode=cv2.BORDER_REPLICATE)
        Mb = _slopes(B, f.ravel(), R)[0] * up / fade
        at = tuple(int(x) for x in np.clip(np.array(at) + (i, j), 0, 2 * R))
        left = _peak(Mb, at, k)[1]
        new = Mb - cv2.dilate(Ma, wide)
        # how far off every line across the strip is: the mark, moved as its own
        # edge would have been, so an unsteady mark cancels out of the change
        g = (np.indices(new.shape) - np.array(at)[:, None, None]) / z
        line = q + np.concatenate([g[0][..., None] * N, g[1][..., None] * N], -1)
        off = K._move_px(line.reshape(-1, 4), v)[0].reshape(new.shape)
        best = np.unravel_index(new.argmax(), new.shape)
        # a corrected stroke crosses the old one, or starts where it does; one that
        # merely runs the right way next to it is some other line
        cross = (g[0] * g[1] <= 0) | (np.abs(g).min(0) <= mark / z)
        fits = np.unravel_index(np.where((off <= mark / z) & cross, new, -np.inf).argmax(), new.shape)
        if left >= 0.5 * a0:
            beside = was > mark / z and new[fits] >= 0.5 * typ
            r["state"], spot = ("beside", fits) if beside else ("same", at)
        elif new[best] < 0.5 * typ:
            r["state"] = "gone"
            return r
        else:
            spot, now = best, float(off[best])
            r["state"] = ("right" if now <= mark / z else "closer" if now < was - t / z
                          else "further" if now > was + t / z else "as_far")
        r["now_px"] = round(float(off[spot]), 1)
        now = line[spot] + np.r_[lag[0] * N, lag[1] * N] / z
        r["now"] = _round(now)
        r["corrected"] = _round(K.rectify(now, v)[0]) if off[spot] > mark / z else None
        return r

    out = []
    for q, v in zip(np.asarray(lines, float).reshape(-1, 4), np.asarray(to, float).reshape(-1, 3)):
        out.append(follow(q, v))
    return C.readout(out, "ok", **cond)


# --- self-check ----------------------------------------------------------------

def _example():
    """One sheet photographed twice, with corrections made in between, and a
    photograph of another: (first, second, other, the true map, the lines, their point)."""
    def sheet(seed, strokes):
        r, im = np.random.default_rng(seed), np.full((900, 1200), 235, np.uint8)
        for _ in range(140):
            p, a, n = r.uniform([40, 40], [1160, 860]), r.uniform(0, np.pi), r.uniform(20, 90)
            d = n / 2 * np.array([np.cos(a), np.sin(a)])
            cv2.line(im, *(tuple(int(x) for x in e) for e in (p - d, p + d)), int(r.integers(60, 170)), 2, cv2.LINE_AA)
        for s in strokes:
            cv2.line(im, *(tuple(int(round(x)) for x in e) for e in (s[:2], s[2:])), 50, 3, cv2.LINE_AA)
        return im

    def photo(im, seed):
        c = np.float32([[0, 0], [1200, 0], [1200, 900], [0, 900]])
        P = cv2.getPerspectiveTransform(c, np.float32([[70, 40], [960, 90], [1010, 760], [30, 700]]))
        out = cv2.GaussianBlur(cv2.warpPerspective(im, P, (1050, 800), borderValue=120), (0, 0), 0.7).astype(float)
        return np.clip(out * 0.9 + np.random.default_rng(seed).normal(0, 4, out.shape), 0, 255).astype(np.uint8), P

    v = np.array([3000.0, 300.0, 1.0])
    want = [K.rectify(np.array(s, float), v)[0] for s in
            ((150, 200, 520, 205), (640, 150, 1050, 180), (140, 430, 560, 420), (620, 520, 1080, 480),
             (200, 700, 640, 640), (690, 740, 1100, 680))]
    def turned(s, px):
        n = np.array([s[1] - s[3], s[2] - s[0]]) / np.hypot(s[2] - s[0], s[3] - s[1])
        return s + px * np.r_[n, -n]
    drawn = [turned(s, px) for s, px in zip(want, (18, -20, 22, 0, -17, 0))]
    # corrected, left, corrected with the old one left in, never wrong, rubbed
    # out, and a right one drawn again three marks off
    two, P = photo(sheet(1, [want[0], drawn[1], drawn[2], want[2], want[3], turned(want[5], 27)]), 2)
    return sheet(1, drawn), two, photo(sheet(7, want), 3)[0], P, drawn, v


def _demo():
    one, two, other, P, drawn, v = _example()
    up = line_up(one, two)
    far = np.array([[60, 60], [1140, 60], [1140, 840], [60, 840]], float)
    off = np.hypot(*(F.transfer(far, np.array(up["value"])) - F.transfer(far, P)).T).max()
    assert up["verdict"] == "ok" and off < 2, (up["conditioning"], off)
    r = changes(one, two, up["value"], drawn, [v] * 6)
    assert [x["state"] for x in r["value"]] == ["right", "same", "beside", "same", "gone", "further"], r
    assert abs(r["value"][0]["was_px"] - 18) < 1 and r["value"][0]["now_px"] < 3, r["value"][0]
    assert r["value"][0]["corrected"] is None and r["value"][1]["corrected"], r["value"][:2]

    assert line_up(one, other)["verdict"] == "undetermined"
    assert changes(one, other, P, drawn, [v] * 6)["verdict"] == "undetermined"
    print(f"stages.py self-check passed  (two photographs lined up to {off:.1f} px, six lines "
          "told apart, another drawing refused twice)")


if __name__ == "__main__":
    _demo()
