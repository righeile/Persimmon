"""The marks as a vector PDF, or as a transparent layer for a painting app.

A marks file says where every line is; it does not let anyone look at them.
This draws the same overlay the page draws, as real vector geometry, so it can
go into Illustrator or onto a sheet of paper beside the drawing. When the
drawing's real size is known the page is that size, so a print can be laid on
the drawing itself.

Only the geometry is vector. The picture underneath is a photograph or a scan
and goes in as pixels, on its own layer, so it can be deleted and the line
work kept. Hidden layers are not drawn -- what is exported is what was on
screen, the corrections with it.
"""
from __future__ import annotations

import io

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt                                  # noqa: E402
import numpy as np                                               # noqa: E402
from matplotlib.collections import LineCollection                # noqa: E402
from matplotlib.font_manager import FontProperties               # noqa: E402
from matplotlib.lines import Line2D                              # noqa: E402
from matplotlib.patches import Polygon, PathPatch              # noqa: E402
from matplotlib.path import Path                                 # noqa: E402
from mpl_toolkits.axes_grid1.anchored_artists import AnchoredSizeBar   # noqa: E402

from labkit import plots as P                                    # noqa: E402

# `labkit.plots` sets pdf.fonttype 42 at import, so the key below goes out as
# text and not as outlines. Importing it is the whole reason it is imported.
_ = P.MM

LONG_SIDE_IN = 10.0          # the long edge of a page with no real size, in inches
MAX_IN = 200.0               # no PDF reader has to open a longer page than this
# Widths are POINTS on the page, not pixels of the picture. Scaling them with
# the picture put a 3.9 pt stroke -- 29 picture pixels -- over a watercolour.
LW_PT = 0.9
POLY_KINDS = ("arc", "arch", "polygon", "axis", "posts")
PAIR_KINDS = ("figures", "pairs", "landmark", "shadow")


def _axes(w, h, long_in):
    """One axes filling the page, in picture coordinates, y downward."""
    matplotlib.rcParams["font.family"] = P.FONTS["arial"]
    long_px = max(w, h)
    fig = plt.figure(figsize=(long_in * w / long_px, long_in * h / long_px))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, w)
    ax.set_ylim(h, 0)
    ax.set_aspect("equal")
    ax.axis("off")
    return fig, ax


def _family(ax, L, lw=LW_PT):
    c = L.get("color", "#000000")
    for s in L.get("lines") or []:
        ax.plot([s[0], s[2]], [s[1], s[3]], color=c, lw=lw, solid_capstyle="round")
    for q in L.get("curves") or []:
        q = np.asarray(q, float)
        ax.plot(q[:, 0], q[:, 1], color=c, lw=lw, solid_capstyle="round")
    vp = L.get("vp")
    if not vp:
        return
    # the ray, not the point: a vanishing point is usually off the page, and
    # what the eye needs is where the lines are heading
    for s in L.get("lines") or []:
        ax.plot([(s[0] + s[2]) / 2, vp[0]], [(s[1] + s[3]) / 2, vp[1]],
                color=c, lw=lw * 0.5, ls=(0, (2, 4)), alpha=0.55)
    if 0 <= vp[0] <= ax.get_xlim()[1] and 0 <= vp[1] <= ax.get_ylim()[0]:
        ax.plot(vp[0], vp[1], marker="+", ms=9, mew=lw * 1.6, color=c)


def pdf(doc, image=None, px_per_mm=None, inches=False):
    """The overlay in `doc` as PDF bytes. `image` is the picture, or None.

    With `px_per_mm` the page is the drawing's own size, and it carries a bar
    of a round length: a printer left on "fit to page" shrinks the drawing
    without a word, and a ruler on the bar says so.
    """
    w, h = int(doc["w"]), int(doc["h"])
    fig, ax = _draw(doc, image, max(w, h) / px_per_mm / 25.4 if px_per_mm else LONG_SIDE_IN)
    if px_per_mm:
        unit, mm, lengths = ("in", 25.4, (4, 2, 1)) if inches else ("mm", 1.0, (100, 50, 20, 10))
        n = next((n for n in lengths if n * mm * px_per_mm <= w / 3), None)
        if n:
            ax.add_artist(AnchoredSizeBar(
                ax.transData, n * mm * px_per_mm, f"{n} {unit} when printed at 100 %",
                "lower right", pad=0.5, borderpad=0.6, sep=2,
                fontproperties=FontProperties(size=6))).patch.set(ec="none", alpha=0.75)
    buf = io.BytesIO()
    fig.savefig(buf, format="pdf")
    plt.close(fig)
    return buf.getvalue()


def png(doc):
    """The overlay alone, on nothing, with a pixel for every pixel of the
    picture: a layer to lay over it in a painting app."""
    w, h = int(doc["w"]), int(doc["h"])
    fig, _ax = _draw(doc, None, LONG_SIDE_IN)
    dpi = max(w, h) / LONG_SIDE_IN
    fig.set_size_inches((w + 0.01) / dpi, (h + 0.01) / dpi)     # the canvas rounds down
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, transparent=True)
    plt.close(fig)
    return buf.getvalue()


def _draw(doc, image, long_in):
    """The figure both are made of: (figure, axes).

    `doc` is what the page sends: {w, h, layers, horizon, moves}. Each layer
    carries its own colour and, for a surface, the quad the page computed --
    the geometry is worked out in one place and drawn in two, rather than
    written twice.
    """
    w, h = int(doc["w"]), int(doc["h"])
    fig, ax = _axes(w, h, long_in)
    if image is not None:
        # "none" is the picture's own pixels; anything else is resampled to the
        # figure's 100 an inch, which put a 4000 px scan in at 1000
        ax.imshow(image, extent=(0, w, h, 0), interpolation="none", zorder=0)
    lw = LW_PT

    hz = doc.get("horizon")
    if hz and abs(hz[1][0] - hz[0][0]) > 1e-6:
        (ax0, ay0), (bx, by) = hz[0], hz[1]
        def y_at(x):
            return ay0 + (x - ax0) * (by - ay0) / (bx - ax0)
        ax.plot([0, w], [y_at(0), y_at(w)],
                color=doc.get("horizon_color") or "#00e676", lw=lw,
                ls=(0, (7, 5)), zorder=3)

    keys = []
    for L in doc.get("layers") or []:
        if L.get("hidden"):
            continue
        c = L.get("color", "#000000")
        kind = L.get("kind")
        if kind == "family":
            _family(ax, L, lw)
        elif kind == "surface":
            q = L.get("quad")
            if q:
                ax.add_patch(Polygon(q, closed=True, facecolor=c, alpha=0.18,
                                     edgecolor="none", zorder=1))
                ax.add_patch(Polygon(q, closed=True, fill=False, edgecolor=c,
                                     lw=lw, zorder=2))
        elif kind == "ellipse":
            # the rings are geometry the page worked out, like a surface's quad
            rings, marks = L.get("rings") or [], L.get("pts") or []
            for ring in rings:
                ax.add_patch(Polygon(ring, closed=True, fill=False, edgecolor=c, lw=lw))
            # the circle this picture's own camera casts, when it differs from the
            # one drawn against: faint, as on screen
            for true in L.get("rings_true") or []:
                if not true:
                    continue
                ax.add_patch(Polygon(true, closed=True, fill=False,
                                     edgecolor=c, lw=lw, ls=(0, (3, 3)), alpha=0.45))
            if marks:
                q = np.asarray(marks, float)
                ax.plot(q[:, 0], q[:, 1], ls="none", marker="o", ms=LW_PT * 2.4, color=c)
            if not rings and not marks:
                continue
        elif kind == "arch" and L.get("arches"):
            # an arcade: every arch on one wall, built under one camera
            # the curve goes out as the Bezier it is on the page, control
            # points and all, so the PDF carries the same path the hand
            # adjusted and a drawing program opens it with its handles on
            far = L.get("bez_far") or [None] * len(L["arches"])
            ridge = L.get("vault") or [None] * len(L["arches"])
            for a, bz, fz, rg in zip(L["arches"],
                                     L.get("bez") or [None] * len(L["arches"]),
                                     far, ridge):
                # a vault's far limb, and the ridge and springing joins to it
                for P4 in (fz or []):
                    v = [P4[0], P4[1], P4[2], P4[3]]
                    ax.add_patch(PathPatch(Path(v, [Path.MOVETO] + [Path.CURVE4] * 3),
                                           fill=False, edgecolor=c, lw=lw))
                if fz and bz:
                    for j in ([bz[0][0], fz[0][0]], [bz[-1][3], fz[-1][3]],
                              rg or []):
                        if len(j) == 2:
                            ax.plot([j[0][0], j[1][0]], [j[0][1], j[1][1]],
                                    color=c, lw=lw * 0.7, alpha=0.75)
                if bz:
                    v, co = [bz[0][0]], [Path.MOVETO]
                    for P4 in bz:
                        v += [P4[1], P4[2], P4[3]]
                        co += [Path.CURVE4] * 3
                    ax.add_patch(PathPatch(Path(v, co), fill=False,
                                           edgecolor=c, lw=lw))
                else:
                    q = np.asarray(a, float)
                    ax.plot(q[:, 0], q[:, 1], color=c, lw=lw)
            if L.get("pts"):
                q = np.asarray(L["pts"], float)
                ax.plot(q[:, 0], q[:, 1], ls="none", marker="o",
                        ms=LW_PT * 2.4, color=c)
        elif kind == "pattern":
            for q, shade in zip(L.get("polys") or [], L.get("shaded") or []):
                ax.add_patch(Polygon(q, closed=True, fill=shade, ec=c, fc=c,
                                     alpha=0.35 if shade else 1.0, lw=lw * 0.5))
            if L.get("paths"):                  # a drawn repeat's open lines
                ax.add_collection(LineCollection(L["paths"], colors=c, linewidths=lw * 0.5))
            if L.get("pts"):
                p = np.asarray(L["pts"], float)
                ax.plot(p[:, 0], p[:, 1], ls="none", marker="o", ms=LW_PT * 2.4, color=c)
        elif kind in POLY_KINDS:
            for run in (L.get("pts") or [], L.get("far") or []):
                if not run:
                    continue
                p = np.asarray(run, float)
                if kind == "polygon":
                    p = np.vstack([p, p[:1]])
                ax.plot(p[:, 0], p[:, 1], color=c, lw=lw)
                ax.plot(p[:, 0], p[:, 1], ls="none", marker="o",
                        ms=LW_PT * 2.4, color=c)
        elif kind == "vault":
            for r in L.get("ribs") or []:
                p = np.asarray(r["pts"], float)
                ax.plot(p[:, 0], p[:, 1], color=c, lw=lw, ls="-" if r["found"] else (0, (4, 3)))
        elif kind in PAIR_KINDS:
            for q in L.get("pairs") or []:
                p = np.asarray(q, float)
                if len(p) > 2:                  # a shadow's three: closed round
                    p = np.vstack([p, p[:1]])
                ax.plot(p[:, 0], p[:, 1], color=c, lw=lw)
                ax.plot(p[:, 0], p[:, 1], ls="none", marker="o",
                        ms=LW_PT * 2.6, color=c)
        else:
            continue
        keys.append(Line2D([], [], color=c, lw=1.6, label=L.get("name", kind)))

    # What has to move and where to, in a colour of its own, with how far.
    said = {}
    for m in doc.get("moves") or []:
        q = np.asarray(m["path"], float).reshape(-1, 2)
        c, ls = m["color"], (0, (5, 3)) if m.get("dash") else "-"
        ax.plot(q[:, 0], q[:, 1], color=c, lw=lw * 1.3, ls=ls, zorder=4)
        if m.get("by"):              # at the end nearer the middle and growing toward it: on the page
            e = min(q[0], q[-1], key=lambda p: np.hypot(*(p - (w / 2, h / 2))))
            right, low = e[0] > w / 2, e[1] > h / 2
            ax.annotate(m["by"], e, (-3 if right else 3, 3 if low else -3), textcoords="offset points",
                        ha="right" if right else "left", va="bottom" if low else "top",
                        fontsize=5.5, color=c, zorder=5,
                        bbox=dict(fc="white", ec="none", alpha=0.75, pad=0.6))
        said.setdefault(m["label"], Line2D([], [], color=c, lw=1.6, ls=ls, label=m["label"]))
    keys += said.values()

    if keys:
        # Inside the axes, because the page is the picture's own shape and a
        # strip below it would change that.
        ax.legend(handles=keys, loc="lower left", fontsize=6, frameon=True,
                  framealpha=0.75, facecolor="white", edgecolor="none",
                  borderpad=0.4, labelspacing=0.3)
    return fig, ax
