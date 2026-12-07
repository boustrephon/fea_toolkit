"""
Storey-level displacement, drift, and shear calculations.
=============================================================================

Methodology
-----------
Each storey's nodal displacements are decomposed into a **rigid-body**
motion consisting of two translations (Ux, Uy) and one rotation (Rz)
about the storey **centre of mass (CM)**.

Rigid-body fit
~~~~~~~~~~~~~~
For a storey with *n* nodes at positions (xᵢ, yᵢ) having displacements
(uxᵢ, uyᵢ), and CM at (x̄, ȳ), the rigid-body assumption gives::

    uxᵢ = Ux − Rz · (yᵢ − ȳ)
    uyᵢ = Uy + Rz · (xᵢ − x̄)

These 2n equations are solved via least squares for the 3 unknowns
(Ux, Uy, Rz).  The result is the **best-fit** rigid-body motion —
the storey-level average translation and twist.

Outlier rejection (two-pass)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Not all nodes on a storey move with the floor (e.g. cantilever signs,
parapets, isolated equipment supports).  A two-pass approach handles
this:

1. **Pass 1**: fit rigid body to all nodes.
2. **Residual**: compute the resultant error at each node.
3. **Rejection**: any node whose residual exceeds
   ``outlier_threshold × median(residual)`` is flagged.
4. **Pass 2**: re-fit using only the inlier nodes.

Peak displacement
~~~~~~~~~~~~~~~~~
The peak displacement at a storey is the maximum resultant
``sqrt(uxᵢ² + uyᵢ²)`` evaluated at **every** node on that storey
using the fitted (Ux, Uy, Rz).  This naturally captures torsional
amplification — a positive Rz increases displacement on one side
of the CM and reduces it on the other.  The peak is at whichever
corner is worst.

Storey drifts
~~~~~~~~~~~~~
Between consecutive storeys *j* and *j-1*::

    Drift_X  = (Uxⱼ − Uxⱼ₋₁) / (Zⱼ − Zⱼ₋₁)
    Drift_Y  = (Uyⱼ − Uyⱼ₋₁) / (Zⱼ − Zⱼ₋₁)
    Drift_Rz = (Rzⱼ − Rzⱼ₋₁) / (Zⱼ − Zⱼ₋₁)

Peak drift is a conservative bound computed using the maximum
distance from the CM to any node on the upper storey.

Modal drifts (CQC combination)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
For each mode *m*, nodal eigenvector displacements are extracted and
a rigid-body fit is performed per storey.  Per-mode inter-storey
drifts are then combined using the **Complete Quadratic Combination**
(CQC) formula::

    Drift_total = sqrt( Σᵢ Σⱼ ρᵢⱼ · Driftᵢ · Driftⱼ )

where ρᵢⱼ is the correlation coefficient between modes *i* and *j*
based on their frequency ratio and damping ratio (Der Kiureghian,
1981).

Storey shears
~~~~~~~~~~~~~
Storey shear forces are computed by summing element-end forces at all
nodes belonging to each storey level.  This gives the net force
transmitted through that storey for any load case.

Storey stability coefficient (P-Δ)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The second-order (P-Δ) sensitivity of the lateral system is screened with
the story stability coefficient ``θ = P·Δ/(V·h)`` — ``P`` the cumulative
gravity load above the storey, ``Δ`` the storey drift displacement, ``V``
the storey shear and ``h`` the storey height.  ``θ`` is a **first-order
estimate** of the P-Δ effect (a screening flag, not a substitute for a P-Δ
analysis): below 0.10 it is negligible, above 0.25 a rigorous second-order
analysis is required, and above 0.33 (FEMA 356's linear-procedure ``θ_max``) the
structure is potentially unstable.  See
:func:`storey_stability_coefficient`.

References
----------
- Der Kiureghian, A. (1981).  "A response spectrum method for
  random vibration analysis of MDOF systems."  *Earthquake
  Engineering & Structural Dynamics*, 9(5), 419–435.
- Wilson, E. L., Der Kiureghian, A., & Bayo, E. P. (1981).  "A
  replacement for the SRSS method in seismic analysis."  *Earthquake
  Engineering & Structural Dynamics*, 9(2), 187–194.
"""

from __future__ import annotations

import logging
import math
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

import numpy as np

try:
    import pandas as pd
except ImportError:  # pragma: no cover — pandas is optional (Rhino 8 CPython)

    class _MissingPandas:
        """Raise a clear error when a storey function needs pandas.

        pandas is not a required dependency of the toolkit (see
        ``pyproject.toml`` core deps) and is absent from Rhino 8's
        bundled CPython.  The module must still import so that
        ``import fea_toolkit`` works without it; only actually calling a
        storey-response function raises.
        """

        def __getattr__(self, _name: str):
            raise RuntimeError(
                "storey-response calculations require pandas, which is not "
                "installed in this Python environment (pip install pandas)."
            )

    pd = _MissingPandas()  # type: ignore[assignment]

from .sap_data import patterns_from_case

logger = logging.getLogger(__name__)

# ========================================================================
# Dataclasses
# ========================================================================


@dataclass
class StoreyRigidBody:
    """Rigid-body fit result for one storey under one load case.

    Attributes:
        storey: Storey name (e.g. ``"Storey 1"``).
        elevation: Storey Z coordinate.
        x_cm: Centre-of-mass X coordinate of the storey nodes.
        y_cm: Centre-of-mass Y coordinate of the storey nodes.
        Ux: Average X translational displacement at the CM.
        Uy: Average Y translational displacement at the CM.
        Rz: Twist (rotation about Z, radians, positive anticlockwise).
        rms_residual: RMS of the fit residual — small = good rigid-body fit.
        n_nodes: Number of nodes used in the fit (after outlier rejection).
        n_outliers: Number of nodes rejected as outliers.
        peak_disp: Maximum resultant displacement at any node
            (Ux, Uy + Rz lever-arm evaluated at all node positions).
    """

    storey: str
    elevation: float
    x_cm: float
    y_cm: float
    Ux: float
    Uy: float
    Rz: float
    rms_residual: float
    n_nodes: int
    n_outliers: int
    peak_disp: float


# ========================================================================
# Node-to-storey assignment
# ========================================================================


def assign_nodes_to_storeys(md, stories, z_tolerance: float = 0.5):
    """Group node IDs by storey based on Z proximity or stored membership.

    If a :class:`StoryLevel` has ``node_ids`` populated (from area-element
    or node-clustering detection), those IDs are used directly for that
    storey.  Otherwise (e.g. ``story_table`` / ``s2k_table``-derived stories,
    which declare only names and elevations), distance-based matching is used
    as a fallback.

    Each node is assigned to the **nearest** storey whose elevation is
    within ``z_tolerance/2``.  A node is never assigned to more than
    one storey.

    Args:
        md: Parsed :class:`~fea_toolkit.model.sap_data.SAPModelData`.
        stories: List of :class:`StoryLevel` objects.
        z_tolerance: Maximum intended Z distance between a node and a
            storey elevation for matching; the matching half-band is
            ``z_tolerance / 2`` (a node is assigned to a storey when it
            lies within this half-band).

    Returns:
        ``{storey_name: [node_id, ...]}`` dict.
    """
    if not hasattr(md, "nodes"):
        return {}
    assignments: dict[str, list[str]] = {s.name: [] for s in stories}
    half_band = z_tolerance / 2
    # Precompute sets for O(1) membership checks
    node_id_sets: dict[str, set] = {}
    for s in stories:
        if s.node_ids is not None:
            node_id_sets[s.name] = set(s.node_ids)
    for nid, nd in md.nodes.items():
        best = None
        best_dist = float("inf")
        for s in stories:
            # Use stored membership when available
            nset = node_id_sets.get(s.name)
            if nset is not None:
                if nid in nset:
                    assignments[s.name].append(nid)
                    best = None  # skip distance fallback
                    break
            else:
                dist = abs(nd.z - s.elevation)
                if dist <= half_band and dist < best_dist:
                    best = s.name
                    best_dist = dist
        if best is not None:
            assignments[best].append(nid)
    return assignments


# ========================================================================
# Centre of mass per storey
# ========================================================================


def storey_centroids(
    md, stories, node_masses: Optional[dict[str, float]] = None, z_tolerance: float = 0.5
):
    """Compute centre of mass for each storey.

    Args:
        md: Parsed :class:`~fea_toolkit.model.sap_data.SAPModelData`.
        stories: List of :class:`StoryLevel` objects.
        node_masses: Optional ``{node_id: mass}``.  If ``None``, the
            geometric centroid (equal weight per node) is used.
        z_tolerance: Passed to :func:`assign_nodes_to_storeys` to ensure
            the same node-to-storey assignment as used elsewhere.

    Returns:
        ``{storey_name: (x_cm, y_cm)}`` dict.
    """
    assign = assign_nodes_to_storeys(md, stories, z_tolerance)
    centroids: dict[str, tuple[float, float]] = {}
    for s in stories:
        nids = assign.get(s.name, [])
        if not nids:
            centroids[s.name] = (0.0, 0.0)
            continue
        xs, ys, ws = [], [], []
        for nid in nids:
            nd = md.nodes.get(nid)
            if nd is None:
                continue
            w = node_masses.get(nid, 1.0) if node_masses else 1.0
            xs.append(nd.x * w)
            ys.append(nd.y * w)
            ws.append(w)
        total_w = sum(ws)
        centroids[s.name] = (
            sum(xs) / total_w if total_w > 0 else 0.0,
            sum(ys) / total_w if total_w > 0 else 0.0,
        )
    return centroids


# ========================================================================
# Rigid-body fit
# ========================================================================


def rigid_body_fit(
    ux: np.ndarray,
    uy: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    x_cm: float,
    y_cm: float,
    outlier_threshold: float = 3.0,
) -> tuple[float, float, float, float, int, int, np.ndarray]:
    """Least-squares rigid-body fit about centre of mass.

    Solves::

        uxᵢ = Ux − Rz · (yᵢ − y_cm)
        uyᵢ = Uy + Rz · (xᵢ − x_cm)

    with two-pass outlier rejection.

    Args:
        ux: Nodal X displacements (1-D, same length).
        uy: Nodal Y displacements (1-D, same length).
        x: Nodal X coordinates.
        y: Nodal Y coordinates.
        x_cm: Centre-of-mass X coordinate.
        y_cm: Centre-of-mass Y coordinate.
        outlier_threshold: Residual threshold in multiples of median
            absolute residual.  Nodes exceeding this are rejected.

    Returns:
        ``(Ux, Uy, Rz, rms_residual, n_used, n_rejected, mask)`` tuple.
    """
    n = len(ux)
    x_tilde = x - x_cm
    y_tilde = y - y_cm

    # Pass 1: fit all nodes using 2n equations
    # [1,  0, -ỹᵢ]   [Ux]   [uxᵢ]
    # [0,  1,  x̃ᵢ] · [Uy] = [uyᵢ]
    #                  [Rz]
    A = np.zeros((2 * n, 3))
    b = np.zeros(2 * n)
    for i in range(n):
        A[2 * i, 0] = 1.0
        A[2 * i, 2] = -y_tilde[i]
        b[2 * i] = ux[i]
        A[2 * i + 1, 1] = 1.0
        A[2 * i + 1, 2] = x_tilde[i]
        b[2 * i + 1] = uy[i]

    theta, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
    Ux1, Uy1, Rz1 = theta[0], theta[1], theta[2]

    # Compute residuals
    ux_pred = Ux1 - Rz1 * y_tilde
    uy_pred = Uy1 + Rz1 * x_tilde
    res = np.sqrt((ux - ux_pred) ** 2 + (uy - uy_pred) ** 2)

    # Outlier rejection
    med_res = np.median(res)
    mask = np.ones(n, dtype=bool) if med_res < 1e-12 else res < outlier_threshold * med_res

    n_outliers = n - int(mask.sum())

    n_inliers = int(mask.sum())

    # Pass 2: fit inliers only
    if n_outliers > 0 and n_inliers >= 2:
        n2 = n_inliers
        A2 = np.zeros((2 * n2, 3))
        b2 = np.zeros(2 * n2)
        idx = np.where(mask)[0]
        for k, i in enumerate(idx):
            A2[2 * k, 0] = 1.0
            A2[2 * k, 2] = -y_tilde[i]
            b2[2 * k] = ux[i]
            A2[2 * k + 1, 1] = 1.0
            A2[2 * k + 1, 2] = x_tilde[i]
            b2[2 * k + 1] = uy[i]
        theta2, _, _, _ = np.linalg.lstsq(A2, b2, rcond=None)
        Ux, Uy, Rz = theta2[0], theta2[1], theta2[2]
        ux_pred2 = Ux - Rz * y_tilde[mask]
        uy_pred2 = Uy + Rz * x_tilde[mask]
        res2 = np.sqrt((ux[mask] - ux_pred2) ** 2 + (uy[mask] - uy_pred2) ** 2)
        rms = float(np.sqrt(np.mean(res2**2)))
    else:
        # Fall back to Pass-1 fit using ALL nodes; reset counts accordingly
        Ux, Uy, Rz = Ux1, Uy1, Rz1
        rms = float(np.sqrt(np.mean(res**2)))
        n_inliers = n
        n_outliers = 0

    return Ux, Uy, Rz, rms, n_inliers, n_outliers, mask


# ========================================================================
# Peak displacement at worst-node location
# ========================================================================


def peak_displacement(
    x: np.ndarray,
    y: np.ndarray,
    x_cm: float,
    y_cm: float,
    Ux: float,
    Uy: float,
    Rz: float,
) -> float:
    """Maximum resultant displacement at any node position.

    Evaluates the rigid-body field at each node and returns the
    maximum ``sqrt(uxᵢ² + uyᵢ²)``.
    """
    x_tilde = x - x_cm
    y_tilde = y - y_cm
    ux_i = Ux - Rz * y_tilde
    uy_i = Uy + Rz * x_tilde
    return float(np.max(np.sqrt(ux_i**2 + uy_i**2)))


# ========================================================================
# Full storey displacement pipeline
# ========================================================================


def storey_displacements(
    md,
    stories,
    node_ux: dict[str, float],
    node_uy: dict[str, float],
    node_masses: Optional[dict[str, float]] = None,
    outlier_threshold: float = 3.0,
    z_tolerance: float = 0.5,
) -> pd.DataFrame:
    """Compute rigid-body storey displacements for a load case.

    Args:
        md: Parsed :class:`~fea_toolkit.model.sap_data.SAPModelData`.
        stories: List of :class:`StoryLevel` objects.
        node_ux: ``{node_id: displacement}`` for the X DOF.
        node_uy: ``{node_id: displacement}`` for the Y DOF.
        node_masses: Optional ``{node_id: mass}`` for CM calculation.
            ``None`` → geometric centroid.
        outlier_threshold: See :func:`rigid_body_fit`.
        z_tolerance: See :func:`assign_nodes_to_storeys`.

    Returns:
        DataFrame with columns: Storey, Elevation, X_cm, Y_cm, Ux, Uy,
        Rz, Peak_disp, RMS_residual, R_max, N_nodes, N_outliers.

    Examples:
        >>> from fea_toolkit.model.storey_response import storey_displacements
        >>> df = storey_displacements(md, stories, node_ux, node_uy)
        >>> df["Peak_disp"].max()  # peak storey displacement
    """
    assign = assign_nodes_to_storeys(md, stories, z_tolerance)
    cm = storey_centroids(md, stories, node_masses, z_tolerance=z_tolerance)

    rows = []
    for s in stories:
        nids = assign.get(s.name, [])
        if len(nids) < 2:
            rows.append(_empty_row(s))
            continue

        x_a, y_a, ux_a, uy_a = [], [], [], []
        for nid in nids:
            nd = md.nodes.get(nid)
            if nd is None:
                continue
            ux_val = node_ux.get(nid, 0.0)
            uy_val = node_uy.get(nid, 0.0)
            if ux_val is None or uy_val is None:
                continue
            x_a.append(nd.x)
            y_a.append(nd.y)
            ux_a.append(ux_val)
            uy_a.append(uy_val)

        if len(x_a) < 2:
            rows.append(_empty_row(s))
            continue

        x_arr = np.array(x_a)
        y_arr = np.array(y_a)
        ux_arr = np.array(ux_a)
        uy_arr = np.array(uy_a)
        xc, yc = cm.get(s.name, (0.0, 0.0))

        Ux, Uy, Rz, rms, n_used, n_out, _mask = rigid_body_fit(
            ux_arr,
            uy_arr,
            x_arr,
            y_arr,
            xc,
            yc,
            outlier_threshold,
        )
        peak = peak_displacement(x_arr, y_arr, xc, yc, Ux, Uy, Rz)
        # R_max = farthest node-to-CM distance (actual storey geometry)
        r_max = float(np.max(np.sqrt((x_arr - xc) ** 2 + (y_arr - yc) ** 2)))

        rows.append(
            {
                "Storey": s.name,
                "Elevation": s.elevation,
                "X_cm": round(xc, 3),
                "Y_cm": round(yc, 3),
                "Ux": round(Ux, 6),
                "Uy": round(Uy, 6),
                "Rz": round(Rz, 8),
                "Peak_disp": round(peak, 6),
                "RMS_residual": round(rms, 6),
                "R_max": round(r_max, 3),
                "N_nodes": n_used,
                "N_outliers": n_out,
            }
        )

    return pd.DataFrame(rows)


def _empty_row(s):
    return {
        "Storey": s.name,
        "Elevation": s.elevation,
        "X_cm": 0.0,
        "Y_cm": 0.0,
        "Ux": 0.0,
        "Uy": 0.0,
        "Rz": 0.0,
        "Peak_disp": 0.0,
        "RMS_residual": 0.0,
        "R_max": 0.0,
        "N_nodes": 0,
        "N_outliers": 0,
    }


# ========================================================================
# Storey drifts
# ========================================================================


def storey_drifts(
    df_disp: pd.DataFrame,
    stories,
) -> pd.DataFrame:
    """Compute inter-storey drift ratios from storey displacements.

    Args:
        df_disp: Output of :func:`storey_displacements`, sorted by
            elevation.
        stories: List of :class:`StoryLevel` objects, used for elevation
            ordering (must match *df_disp*).

    Returns:
        DataFrame with columns: Storey, Elevation (m), Drift_X, Drift_Y,
        Drift_Rz, Drift_peak, h (m).

    Examples:
        >>> from fea_toolkit.model.storey_response import storey_drifts
        >>> df = storey_drifts(df_disp, stories)
        >>> df["Drift_peak"].max()  # peak inter-storey drift ratio
    """
    if df_disp.empty or len(df_disp) < 2:
        return pd.DataFrame()

    rows = []
    for i in range(1, len(df_disp)):
        prev = df_disp.iloc[i - 1]
        curr = df_disp.iloc[i]
        h = curr["Elevation"] - prev["Elevation"]
        if h < 1e-12:
            continue
        drift_x = (curr["Ux"] - prev["Ux"]) / h
        drift_y = (curr["Uy"] - prev["Uy"]) / h
        drift_rz = (curr["Rz"] - prev["Rz"]) / h
        # Peak drift: triangle-inequality bound using the upper storey's
        # actual farthest node-to-CM distance (R_max).
        r_max = curr["R_max"]
        peak_drift = math.sqrt(drift_x**2 + drift_y**2) + abs(drift_rz) * r_max
        rows.append(
            {
                "Storey": curr["Storey"],
                "Elevation (m)": curr["Elevation"],
                "Drift_X": round(drift_x, 6),
                "Drift_Y": round(drift_y, 6),
                "Drift_Rz": round(drift_rz, 8),
                "Drift_peak": round(peak_drift, 6),
                "h (m)": round(h, 3),
            }
        )

    return pd.DataFrame(rows)


def _rigid_body_steps(
    x: np.ndarray,
    y: np.ndarray,
    ux_stack: np.ndarray,
    uy_stack: np.ndarray,
    x_ref: Optional[float] = None,
    y_ref: Optional[float] = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float]:
    """Fit a rigid body (``Ux, Uy, Rz``) at every step for one level.

    Solves the same least-squares system as :func:`rigid_body_fit` (two
    translations plus a rotation) but vectorised over all time steps, with the
    design matrix built once from the node positions.  The translational
    components are reported at ``(x_ref, y_ref)`` — defaulting to the level's own
    centroid — so a caller that fits several levels against one common reference
    gets translations that are directly comparable.  ``Rz`` is
    reference-independent; ``r_max`` is the farthest node from the fit's
    reference point (the same point the translations are reported at), the lever
    arm multiplying the rotational drift.

    Returns:
        ``(Ux, Uy, Rz, r_max, resid_max)`` — the first three are
        length-``n_steps`` arrays, ``r_max`` is the lever arm, and ``resid_max``
        is the peak (over nodes and steps) residual magnitude — the deformation
        the rigid-body fit cannot represent.
    """
    x_cm = float(np.mean(x))
    y_cm = float(np.mean(y))
    if x_ref is None:
        x_ref = x_cm
    if y_ref is None:
        y_ref = y_cm
    x_t = x - x_ref
    y_t = y - y_ref
    n = x.size
    if n == 1:
        # A single node cannot constrain the rotation — the fit is
        # underdetermined, and ``lstsq`` would infer a spurious twist that moves
        # the reported reference-point translation away from the node's actual
        # motion.  Preserve the node's translation and report no rotation, so a
        # single-node level under uniform translation reads as zero drift.
        # ``r_max`` is still the node's distance from the common reference (kept
        # for the return contract), but the caller compares a single-node upper
        # level against the lower level's field *evaluated at that node*, so it
        # no longer multiplies this lever arm by a separate rotational term.
        return (
            np.asarray(ux_stack[0], dtype=float).copy(),
            np.asarray(uy_stack[0], dtype=float).copy(),
            np.zeros(ux_stack.shape[1], dtype=float),
            float(np.hypot(x[0] - x_ref, y[0] - y_ref)),
            0.0,
        )
    a_mat = np.zeros((2 * n, 3))
    a_mat[0::2, 0] = 1.0
    a_mat[0::2, 2] = -y_t
    a_mat[1::2, 1] = 1.0
    a_mat[1::2, 2] = x_t
    b_mat = np.empty((2 * n, ux_stack.shape[1]))
    b_mat[0::2, :] = ux_stack
    b_mat[1::2, :] = uy_stack
    theta, _, _, _ = np.linalg.lstsq(a_mat, b_mat, rcond=None)
    r_max = float(np.max(np.hypot(x - x_ref, y - y_ref))) if n else 0.0
    # Residual = the part of the nodal motion outside the rigid-body modes.  A
    # level whose motion is not rigid (slab distortion, local modes) has a large
    # residual even when its rigid-body projection is near zero; report it so a
    # zero projection cannot read as "no drift".
    resid = b_mat - a_mat @ theta
    resid_mag = np.hypot(resid[0::2], resid[1::2])
    resid_max = float(np.max(resid_mag)) if resid_mag.size else 0.0
    return theta[0], theta[1], theta[2], r_max, resid_max


def peak_interstorey_drift(
    node_z: dict,
    displacements: dict,
    storey_elevations: Sequence[float],
    z_tolerance: float = 0.5,
    node_xy: Optional[dict] = None,
) -> float:
    """Peak interstorey-drift ratio from per-node displacement histories.

    Lightweight, pandas-free analogue of :func:`storey_drifts` for transient
    (time-history) results.  Each node's history is ``(n_steps, >=2)`` (columns
    X, Y, …) or ``(n_steps,)``; the X/Y components are the first two columns.
    Equivalent elevations are deduplicated, and the structural base must be part
    of *storey_elevations* for the base-to-first-floor interval to be counted.

    Nodes are assigned to their nearest storey elevation within the
    ``z_tolerance / 2`` half-band.  When *node_xy* (``{node_key: (x, y)}``) is
    supplied, each level's motion is reduced by a rigid-body fit — two
    translations plus a rotation, all fit about one common plan reference so a
    pure rigid-body rotation between levels whose centroids differ is not
    misread as translation — so opposite displacements at spatially separated
    nodes do **not** cancel before the drift is computed.  The peak interstorey
    drift is then the translational drift plus the rotational contribution
    (``|ΔRz| · r_max``) plus the upper level's non-rigid residual — the peak
    magnitude of the nodal motion the rigid-body fit cannot represent — so a
    level distorting away from rigid motion still registers against the drift
    threshold instead of reading as zero.  A single-node upper level carries no
    rigid-body rotation of its own, so its drift compares the node's
    displacement with the lower level's rigid-body field *evaluated at that
    node* — not a translation difference plus a separate ``|ΔRz| · r_max`` term,
    which would double-count the lever-arm rotation the node's displacement
    already contains.  Without *node_xy* each level is reduced to the mean of
    its nodes' X / Y histories (identical for a single node per level).
    Consecutive levels are differenced, the magnitude
    normalised by their height interval, and the peak ratio over all intervals
    and time steps is returned.

    Args:
        node_z: ``{node_key: z}`` in model length units.
        displacements: ``{node_key: (n_steps, >=2) or (n_steps,) ndarray}``.
        storey_elevations: Storey elevations (at least two for a meaningful
            interstorey drift).
        z_tolerance: Node→storey matching band (see
            :func:`assign_nodes_to_storeys`).
        node_xy: Optional ``{node_key: (x, y)}`` node positions in model length
            units, enabling the rotational contribution.  ``None`` reduces each
            level to its nodes' mean history.

    Returns:
        The peak interstorey-drift ratio, or ``0.0`` when fewer than two
        storeys resolve or no node carries a usable history.
    """
    # Deduplicate equivalent elevations: a repeated diaphragm / story level
    # would otherwise leave an empty level whose zero-height interval skips the
    # drift between the levels on either side of it.
    elevations = np.unique(np.asarray([float(e) for e in storey_elevations], dtype=float))
    if elevations.size < 2:
        return 0.0

    # Per level, accumulate the signed (ux, uy) histories of every node assigned
    # to that level, together with its position when *node_xy* is given.  The
    # signed components are kept so the drift is computed from relative X / Y
    # displacements, not from independently reduced magnitudes.
    per_level: dict[int, list] = {i: [] for i in range(elevations.size)}
    for key, z in node_z.items():
        hist = displacements.get(key)
        if hist is None:
            continue
        arr = np.asarray(hist, dtype=float)
        if arr.ndim == 2 and arr.shape[1] >= 2:
            ux, uy = arr[:, 0], arr[:, 1]
        elif arr.ndim == 1:
            ux, uy = arr, np.zeros_like(arr)
        else:
            continue
        if ux.size == 0:
            continue
        zi = float(z)
        level = int(np.argmin(np.abs(elevations - zi)))
        if abs(elevations[level] - zi) <= z_tolerance / 2:
            if node_xy is not None:
                xy = node_xy.get(key)
                if xy is None:
                    continue
                x, y = float(xy[0]), float(xy[1])
            else:
                x, y = 0.0, 0.0
            per_level[level].append((x, y, ux, uy))

    # Reduce each level to one rigid-body motion history.  With *node_xy* the
    # (Ux, Uy, Rz) triple is fit per step (vectorised); without it the level is
    # its nodes' mean history (exact for a single node per level).
    #
    # A single plan reference across levels: the per-level fit reports its
    # translations at the level's own centroid, so a pure rigid-body rotation
    # about a common point would otherwise read as a spurious translation
    # between levels whose centroids differ.  Fit every level about the same
    # reference so the (Ux, Uy) components are directly comparable.
    if node_xy is not None:
        xs_by_level = [np.array([c[0] for c in comps]) for comps in per_level.values() if comps]
        if not xs_by_level:
            # No level carries a usable recorded history — return the documented
            # zero rather than concatenating an empty sequence.
            return 0.0
        ys_by_level = [np.array([c[1] for c in comps]) for comps in per_level.values() if comps]
        all_x = np.concatenate(xs_by_level)
        all_y = np.concatenate(ys_by_level)
        ref_x = float(np.mean(all_x)) if all_x.size else 0.0
        ref_y = float(np.mean(all_y)) if all_y.size else 0.0
    else:
        ref_x = ref_y = 0.0
    level_ref: list = [None] * elevations.size
    for i in range(elevations.size):
        comps = per_level[i]
        if not comps:
            continue
        if node_xy is None:
            ux = np.mean(np.vstack([c[2] for c in comps]), axis=0)
            uy = np.mean(np.vstack([c[3] for c in comps]), axis=0)
            level_ref[i] = (ux, uy, None)
            continue
        xs = np.array([c[0] for c in comps])
        ys = np.array([c[1] for c in comps])
        ux_stack = np.vstack([c[2] for c in comps])
        uy_stack = np.vstack([c[3] for c in comps])
        level_ref[i] = _rigid_body_steps(xs, ys, ux_stack, uy_stack, ref_x, ref_y)

    peak = 0.0
    for j in range(1, elevations.size):
        lo, hi = level_ref[j - 1], level_ref[j]
        if lo is None or hi is None:
            continue
        h = float(elevations[j] - elevations[j - 1])
        if h < 1e-12:
            continue
        n = min(lo[0].size, hi[0].size)
        if n == 0:
            continue
        if node_xy is not None and len(per_level[j]) == 1:
            # A single-node upper level carries no rigid-body rotation of its
            # own, so its translation is the node's own motion.  Compare that
            # motion against the lower level's rigid-body field *evaluated at
            # the node* — not against the lower translation plus a separate
            # ``|ΔRz| · r_max`` term, which would double-count the lever-arm
            # rotation the node's displacement already contains.  Two levels
            # sharing one rigid-body motion therefore read as zero drift.
            x_node, y_node, _ux, _uy = per_level[j][0]
            lo_ux = (lo[0] - lo[2] * (y_node - ref_y))[:n]
            lo_uy = (lo[1] + lo[2] * (x_node - ref_x))[:n]
            peak = max(peak, float(np.max(np.hypot(hi[0][:n] - lo_ux, hi[1][:n] - lo_uy)) / h))
            continue
        dux = hi[0][:n] - lo[0][:n]
        duy = hi[1][:n] - lo[1][:n]
        if hi[2] is None:
            peak = max(peak, float(np.max(np.hypot(dux, duy)) / h))
        else:
            drz = hi[2][:n] - lo[2][:n]
            drift = np.hypot(dux, duy) / h + np.abs(drz) / h * hi[3]
            # Deformation the rigid-body fit cannot represent must not read as
            # zero drift: add the upper level's peak non-rigid residual so a
            # distorting level still registers against the collapse threshold.
            # ``hi[4]`` is a scalar (the peak over nodes *and* steps), so adding
            # it to every step and then taking the max is an *independent-peak
            # envelope* — a conservative upper bound for the collapse threshold,
            # not a step-simultaneous combination of translation and residual.
            drift = drift + hi[4] / h
            peak = max(peak, float(np.max(drift)))
    return peak


# ========================================================================
# CQC combination coefficient
# ========================================================================


def _cqc_coeff(f_i: float, f_j: float, zeta: float = 0.05) -> float:
    """CQC cross-modal correlation coefficient."""
    r = f_i / f_j if f_j > 0 else 0
    num = 8 * zeta**2 * (1 + r) * r**1.5
    den = (1 - r**2) ** 2 + 4 * zeta**2 * r * (1 + r) ** 2
    return num / den if den > 0 else 0.0


# ========================================================================
# Modal storey drifts (CQC-combined)
# ========================================================================


def modal_storey_drifts(
    md,
    stories,
    modal: dict,
    n_modes: int = 12,
    damping: float = 0.05,
    z_tolerance: float = 0.5,
    spectrum_periods: Optional[list[float]] = None,
    spectrum_accels: Optional[list[float]] = None,
    node_masses: Optional[dict[str, float]] = None,
) -> pd.DataFrame:
    """Compute CQC-combined storey drifts from modal analysis.

    For each mode, extracts nodal eigenvector displacements, scales
    them by the spectral displacement (Sd = Sa / ω²) when spectrum
    data is provided, fits a rigid-body per storey, computes per-mode
    storey drifts, then combines with CQC.

    Args:
        md: Parsed :class:`~fea_toolkit.model.sap_data.SAPModelData`.
        stories: List of :class:`StoryLevel` objects.
        modal: Modal analysis result (``run_modal_analysis`` output).
        n_modes: Number of modes to include.
        damping: Damping ratio used for the CQC combination.
        z_tolerance: Storey-assignment band (see
            :func:`assign_nodes_to_storeys`).
        spectrum_periods: Optional period axis of the design spectrum
            (s).  If provided along with *spectrum_accels*, each mode
            eigenvector is scaled by the spectral displacement
            Sd = Sa / ω² before drift computation.
        spectrum_accels: Optional spectral acceleration values (m/s²)
            corresponding to *spectrum_periods*.
        node_masses: Optional ``{node_id: mass}``.  Passed to
            :func:`storey_displacements` so the rigid-body fit uses the
            mass centroid.  ``None`` → geometric centroid (equal weight
            per node).

    Returns:
        DataFrame of CQC-combined drift per storey.

    Examples:
        >>> from fea_toolkit.model.storey_response import modal_storey_drifts
        >>> df = modal_storey_drifts(md, stories, modal, n_modes=12)
        >>> df["Drift_CQC"].max()  # peak CQC storey drift
    """
    shapes = modal.get("shapes", {})
    periods = modal.get("periods", [])
    if not shapes or not periods:
        return pd.DataFrame()

    n_avail = min(n_modes, len(periods), len(shapes))
    freqs = [1.0 / max(p, 1e-12) for p in periods[:n_avail]]

    # Per-mode spectral displacement scaling factors
    scale_factors = [1.0] * n_avail
    if spectrum_periods is not None and spectrum_accels is not None:
        spec_p = np.array(spectrum_periods)
        spec_a = np.array(spectrum_accels)
        T_min = float(spec_p.min())
        T_max = float(spec_p.max())
        for m in range(n_avail):
            T_m = periods[m]
            if T_m < T_min or T_m > T_max:
                import warnings

                warnings.warn(
                    f"Mode {m + 1} period T={T_m:.4f}s outside spectrum range "
                    f"[{T_min:.4f}, {T_max:.4f}] — clamping to nearest boundary"
                )
            omega_m = 2.0 * math.pi / max(T_m, 1e-12)
            # Interpolate Sa at T_m
            Sa_m = float(np.interp(T_m, spec_p, spec_a))
            Sd_m = Sa_m / (omega_m * omega_m)
            scale_factors[m] = Sd_m

    # Per-mode storey displacement DataFrames
    mode_dfs: list[pd.DataFrame] = []
    for m in range(n_avail):
        node_shapes = shapes.get(m, {})  # {tag: (dx, dy, dz)}
        scale = scale_factors[m]
        node_ux: dict[str, float] = {}
        node_uy: dict[str, float] = {}
        # Iterate md.nodes (string IDs) and look up each by tag
        for nid, nd in md.nodes.items():
            vec = node_shapes.get(nd.node_tag)
            if vec is not None:
                dx, dy, _dz = vec
                node_ux[nid] = dx * scale
                node_uy[nid] = dy * scale
        df_m = storey_displacements(
            md,
            stories,
            node_ux,
            node_uy,
            z_tolerance=z_tolerance,
            node_masses=node_masses,
        )
        mode_dfs.append(df_m)

    # Compute per-mode drifts
    n_storeys = len(stories)
    n_gaps = max(n_storeys - 1, 0)
    drift_modes = np.zeros((n_gaps, n_avail))  # one per inter-storey gap
    for m in range(n_avail):
        df_drift = storey_drifts(mode_dfs[m], stories)
        for i in range(min(n_gaps, len(df_drift))):
            drift_modes[i, m] = df_drift.iloc[i].get("Drift_peak", 0.0)

    # CQC combination
    rho = np.zeros((n_avail, n_avail))
    for i in range(n_avail):
        for j in range(n_avail):
            rho[i, j] = _cqc_coeff(freqs[i], freqs[j], damping)

    cqc_drift = np.sqrt(np.abs(np.einsum("sm, mn, sn -> s", drift_modes, rho, drift_modes)))

    rows = []
    for i, s in enumerate(stories):
        if i == 0:
            continue  # Base / first storey — no drift yet
        # gap index = i - 1
        rows.append(
            {
                "Storey": s.name,
                "Elevation (m)": s.elevation,
                "Drift_CQC": round(float(cqc_drift[i - 1]), 6),
            }
        )

    return pd.DataFrame(rows)


# ========================================================================
# Storey shears (summed element forces)
# ========================================================================


def storey_shears(
    md,
    stories,
    element_forces: dict,
    z_tolerance: float = 0.5,
) -> pd.DataFrame:
    """Sum element-end forces at each storey level.

    Args:
        md: Parsed :class:`~fea_toolkit.model.sap_data.SAPModelData`.
        stories: List of :class:`StoryLevel` objects.
        element_forces: ``{elem_id: {"F": [Fx, Fy, Fz, Mx, My, Mz],
            "node_i": ..., "node_j": ...}}``.
        z_tolerance: Storey-assignment band (see
            :func:`assign_nodes_to_storeys`).

    Returns:
        DataFrame with columns: Storey, Elevation, Fx, Fy, Fz, Mx, My,
        Mz.

    Examples:
        >>> from fea_toolkit.model.storey_response import storey_shears
        >>> df = storey_shears(md, stories, element_forces)
        >>> df[["Storey", "Fx", "Fy"]]  # storey shear per level
    """
    assign = assign_nodes_to_storeys(md, stories, z_tolerance)
    # Build reverse map: node_id -> storey name
    node_to_storey: dict[str, str] = {}
    for sname, nids in assign.items():
        for nid in nids:
            node_to_storey[nid] = sname

    # Initialise accumulators
    storey_forces: dict[str, dict[str, float]] = {
        s.name: {"Fx": 0.0, "Fy": 0.0, "Fz": 0.0, "Mx": 0.0, "My": 0.0, "Mz": 0.0} for s in stories
    }
    dropped_i: int = 0
    dropped_j: int = 0

    for eid, edata in element_forces.items():
        f_i = edata.get("F_i", edata.get("F", [0.0] * 6))
        f_j = edata.get("F_j", f_i)
        # I-end forces at node_i
        nid_i = edata.get("node_i")
        if nid_i is not None:
            sname = node_to_storey.get(nid_i)
            if sname is not None:
                acc = storey_forces[sname]
                acc["Fx"] += f_i[0]
                acc["Fy"] += f_i[1]
                acc["Fz"] += f_i[2]
                acc["Mx"] += f_i[3]
                acc["My"] += f_i[4]
                acc["Mz"] += f_i[5]
            else:
                dropped_i += 1
        # J-end forces at node_j
        nid_j = edata.get("node_j")
        if nid_j is not None:
            sname = node_to_storey.get(nid_j)
            if sname is not None:
                acc = storey_forces[sname]
                acc["Fx"] += f_j[0]
                acc["Fy"] += f_j[1]
                acc["Fz"] += f_j[2]
                acc["Mx"] += f_j[3]
                acc["My"] += f_j[4]
                acc["Mz"] += f_j[5]
            else:
                dropped_j += 1

    rows = []
    total_dropped = dropped_i + dropped_j
    if total_dropped:
        warnings.warn(
            f"{total_dropped} element-end contribution(s) dropped — "
            f"node has no storey assignment ({dropped_i} I-end, {dropped_j} J-end)"
        )
    for s in stories:
        f = storey_forces[s.name]
        rows.append(
            {
                "Storey": s.name,
                "Elevation": s.elevation,
                "Fx": round(f["Fx"], 1),
                "Fy": round(f["Fy"], 1),
                "Fz": round(f["Fz"], 1),
                "Mx": round(f["Mx"], 1),
                "My": round(f["My"], 1),
                "Mz": round(f["Mz"], 1),
            }
        )

    return pd.DataFrame(rows)


# ========================================================================
# Storey-level force summation (NPZ-friendly, global coordinates)
# ========================================================================

#: Centre-of-magnitude identification methods for :func:`sum_storey_forces`.
#:
#: * ``"bbox"`` (default) — bounding-box midpoint ``((min+max)/2)`` of the
#:   nodes at the level.  Purely geometric, always available, and the same
#:   reference :func:`fea_toolkit._cqc.sum_reactions_with_overturning` uses
#:   at the base, so storey moments and base overturning share one origin.
#: * ``"mass"`` — mass-weighted centre of mass of the nodes at the level.
#:   Physically the right reference for seismic torsion, but it needs
#:   ``node_masses`` and is only as good as the mass idealisation.
CM_METHODS = ("bbox", "mass")


def storey_levels_from_z(z_values, z_tolerance: float = 0.5):
    """Cluster Z coordinates into storey levels.

    Reuses the greedy fixed-anchor 1-D clustering from
    :mod:`fea_toolkit.model.stories`, so level detection here matches
    :func:`~fea_toolkit.model.stories.identify_stories`' node-clustering
    strategy rather than inventing a second convention.

    Args:
        z_values: Iterable of node Z coordinates.
        z_tolerance: Clustering band, in the same units as the coordinates.

    Returns:
        ``[(elevation, [index, ...]), ...]`` ascending by elevation, where
        each index is a position into *z_values*.
    """
    from .stories import _cluster_1d

    vals = np.asarray(list(z_values), dtype=float)
    if vals.size == 0:
        return []
    return sorted(_cluster_1d(vals, z_tolerance), key=lambda c: c[0])


def _level_centroid(xs, ys, masses=None, cm_method: str = "bbox"):
    """Return the ``(cx, cy)`` reference for one level's node coordinates.

    Args:
        xs, ys: Node X / Y coordinates at the level.
        masses: Node masses (required for ``cm_method="mass"``).
        cm_method: ``"bbox"`` (bounding-box midpoint, default) or ``"mass"``.

    Returns:
        ``(cx, cy)`` tuple.

    Raises:
        ValueError: On an unknown *cm_method*, a missing/zero mass total, or
            ``cm_method="mass"`` without *masses*.
    """
    if not xs:
        return 0.0, 0.0
    if cm_method == "mass":
        if masses is None:
            raise ValueError("cm_method='mass' requires node_masses")
        w = np.asarray(masses, dtype=float)
        total = float(w.sum())
        if total <= 0.0:
            raise ValueError("cm_method='mass' requires a positive total mass")
        return (
            float((w * np.asarray(xs, dtype=float)).sum() / total),
            float((w * np.asarray(ys, dtype=float)).sum() / total),
        )
    if cm_method != "bbox":
        raise ValueError(f"cm_method must be one of {CM_METHODS}, got {cm_method!r}")
    return (min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5


def sum_storey_forces(
    node_xyz,
    members,
    *,
    z_tolerance: float = 1e-6,
    levels=None,
    cm_method: str = "bbox",
    node_masses=None,
    horizontal_tol: float = 1e-9,
    mode: str = "cut",
):
    """Sum member forces at each storey level, in global coordinates.

    A storey profile needs **global** components and **elevation-changing**
    members:

    * only members with ``|z_j − z_i| > horizontal_tol`` contribute.  A
      horizontal member's two ends share one elevation, so it adds nothing
      to a level profile.
    * the end forces must already be in the **global** system.  Callers
      rotating from the NPZ's stored local forces do so with
      :func:`~fea_toolkit.model.geometry.get_local_axes`.

    The moment at each level is the member-end moment **plus** the
    force × lever-arm term about the level's reference point — the same
    transformation :func:`fea_toolkit._cqc.sum_reactions_with_overturning`
    applies at the base, so axial offsets drive ``Mx``/``My`` (overturning)
    while shear offsets drive ``Mz`` (torsion).

    *mode* chooses which members contribute at a level:

    * ``"cut"`` (default) — the force transmitted across the horizontal plane
      just above the level, i.e. the **storey shear / overturning of the storey
      above**.  Every member contributes at each level its span contains from
      below-to-above (``z_lo <= z_c < z_hi``): its lower end force at the level
      that end sits on (a level within the clustering band of that end counts
      as the end, so a node clustered into a level is credited as an end force
      rather than an interior cut), and its internal force at the cut for any
      level it passes through with no node there — the latter obtained by
      transporting the lower end force along the member (force constant, moment
      linear).
      That transport is exact for a member carrying no span load; for a loaded
      member the resultant applied between its end and the cut is not
      represented in the archive and is therefore omitted.  Only the lower side
      is used deliberately, so a member is never counted twice at one level
      once as a delivered end force and once as a transmitted internal force.
    * ``"end"`` — only member **ends**, each credited to the level of the node
      it frames into.  By nodal equilibrium this is the level's member-end
      force residual, ``sum(end forces) = -(applied nodal load)
      - (support reaction)`` — the **load path**, not the storey shear.  It is
      *not* "the load arriving at the level": away from the supports it is
      minus the applied **nodal** load, and at a **support level it is the
      reaction**, so a restrained base reads the full accumulated reaction
      (measured: ``DEAD`` reads 1200 kN at the base — the whole gravity
      reaction) rather than ~0.  For a self-equilibrated case every
      *unrestrained* component sums to zero at every level, while a
      *restrained* one sums to the reaction.  It is also blind to a member that
      spans a level without a node there.

    Args:
        node_xyz: ``{node_tag: (x, y, z)}`` node coordinates (model units).
        members: Iterable of ``{"node_i", "node_j", "f_i", "f_j"}``, where
            each force vector is a 6-component **global**
            ``[Fx, Fy, Fz, Mx, My, Mz]`` at the I- and J-end.  A member may
            additionally carry ``span_loads`` (the element-local span-load
            trapezoids ``member_force_at_t`` consumes), ``local_f_i`` (the
            local I-end 6-tuple ``(N, Vy, Vz, T, My, Mz)``), ``angle`` (the
            section rotation in degrees) — when these are present,
            ``mode="cut"`` reconstructs the interior **force** from the global
            I-end force ``f_i`` (which carries the P-Δ chord correction a
            leaning column needs) plus the global load resultant, and the
            interior **moment** from ``member_force_at_t`` instead of the
            force-constant / moment-linear transport — and ``displaced_shape``
            (the second-order bow callable, see
            :func:`~fea_toolkit.model.geometry_frames.bow_shape_from_displacements`),
            which adds the ``N·v`` P-δ term to the reconstructed moment.
        z_tolerance: Elevations within this distance are treated as one level.
            The default (a numerical coincidence tolerance) makes **every**
            distinct node elevation its own level, so no member is lost; pass
            a coarser band (e.g. ``0.5``, the ``identify_stories`` default) to
            group sub-level nodes into storeys.
        levels: Optional explicit level elevations.  When ``None`` the levels
            are derived by clustering the node Z coordinates.
        cm_method: Reference-point rule — ``"bbox"`` (default, bounding-box
            midpoint) or ``"mass"`` (mass-weighted centre of mass).
        node_masses: ``{node_tag: mass}`` — required for ``cm_method="mass"``.
        horizontal_tol: Elevation difference at or below which a member is
            treated as horizontal and skipped.
        mode: Which members contribute at a level — ``"cut"`` (default) or
            ``"end"``; see above.

    Returns:
        List of per-level dicts, ascending by elevation, each with
        ``elevation``, ``cx``, ``cy``, ``Fx`` … ``Mz``, ``n_ends`` (the number
        of contributions summed into the level) and ``n_crossing`` (how many
        of them came from a member crossing the level with no node there).

    Raises:
        ValueError: On an unknown *cm_method* or *mode*, or a missing mass
            input for ``cm_method="mass"``.

    Examples:
        >>> from fea_toolkit.model.storey_response import sum_storey_forces
        >>> levels = sum_storey_forces(node_xyz, members, z_tolerance=0.5)
        >>> levels[0]["Fx"], levels[0]["Mz"]  # base shear and torsion
    """
    from .._cqc import lever_arm_moment
    from .geometry import get_local_axes, member_force_at_t

    node_xyz = {tag: tuple(xyz) for tag, xyz in node_xyz.items()}
    node_tags = list(node_xyz)
    if not node_tags:
        return []

    # ── Levels ────────────────────────────────────────────────────────
    if levels is None:
        level_elevs = [
            c[0] for c in storey_levels_from_z((node_xyz[t][2] for t in node_tags), z_tolerance)
        ]
    else:
        level_elevs = sorted(float(z) for z in levels)
    if not level_elevs:
        return []

    if mode not in ("cut", "end"):
        raise ValueError(f"mode must be 'cut' or 'end', got {mode!r}")

    # ── Reference point per level ─────────────────────────────────────
    # Nodes within the clustering band of the level set its centroid.  A
    # user-supplied level with no node on it falls back to the nearest node
    # elevation(s) so the level still has a reference point and is never
    # silently empty.
    band = max(float(z_tolerance), 1e-12)
    acc: list[dict] = []
    for elev in level_elevs:
        tags = [t for t in node_tags if abs(node_xyz[t][2] - elev) <= band]
        if not tags:
            dmin = min(abs(node_xyz[t][2] - elev) for t in node_tags)
            tags = [t for t in node_tags if abs(abs(node_xyz[t][2] - elev) - dmin) <= band]
        masses = None
        if cm_method == "mass" and node_masses is not None:
            masses = [float(node_masses.get(t, 0.0)) for t in tags]
        cx, cy = _level_centroid(
            [node_xyz[t][0] for t in tags],
            [node_xyz[t][1] for t in tags],
            masses,
            cm_method,
        )
        acc.append(
            {
                "elevation": float(elev),
                "cx": cx,
                "cy": cy,
                "Fx": 0.0,
                "Fy": 0.0,
                "Fz": 0.0,
                "Mx": 0.0,
                "My": 0.0,
                "Mz": 0.0,
                "n_ends": 0,
                "n_crossing": 0,
            }
        )

    def _transport(force, dx, dy, dz):
        """Move a global ``[Fx, Fy, Fz, Mx, My, Mz]`` triple by an offset.

        The force triple is unchanged — no span load is represented — while the
        moment gains the ``r × F`` term of the offset, the inverse of the
        lever-arm term :func:`_credit` adds about a level reference point.
        """
        fx, fy, fz = force[0], force[1], force[2]
        dmx, dmy, dmz = lever_arm_moment(fx, fy, fz, dx, dy, dz)
        return (fx, fy, fz, force[3] + dmx, force[4] + dmy, force[5] + dmz)

    def _reconstruct_member_force(member, p_i, p_j, t):
        """Reconstruct the member's interior force at cut ``t`` (P19 Option A).

        *t* is the parametric position measured from the member's **lower** end
        (the frame ``sum_storey_forces`` uses).  When the member carries the
        local I-end force and its section angle, the local interior force is
        re-expanded with
        :func:`~fea_toolkit.model.geometry_frames.member_force_at_t` — using the
        span-load trapezoids, point loads and/or a ``displaced_shape`` bow when
        supplied — and rotated to global; otherwise ``None`` is returned so the
        caller falls back to the force-constant transport.

        The reconstruction is the **fixed-frame** force resultant
        (``pdelta_shear=False``): the P-δ bow **moment** ``N·v`` is applied, but
        the tangent-section bow **shear** ``d(N·v)/dx`` is dropped.  The force
        components are taken from the solved **global** I-end force (``f_i``)
        plus the global load resultant between the I-end and the cut, so a
        P-Δ leaning column — whose axial load acts through the rotated chord —
        keeps its chord shear even when its ``displaced_shape`` bow is zero; the
        bow **moment** stays on the local reconstruction.  When ``f_i`` is
        absent the force falls back to the rotated local reconstruction.
        """
        local_f_i = member.get("local_f_i")
        f_i = member.get("f_i")
        span_loads = member.get("span_loads")
        point_loads = member.get("point_loads")
        angle = member.get("angle")
        displaced_shape = member.get("displaced_shape")
        # Eligible when the local I-end force and section angle are present AND
        # either the member carries loads to re-expand or a supplied bow adds the
        # P-δ term.  An unloaded member with only a ``displaced_shape`` still
        # reconstructs (its bow contributes N·v), so the second-order correction
        # is not silently dropped; the fallback stays for the all-absent case.
        if (
            local_f_i is None
            or angle is None
            or (not span_loads and not point_loads and displaced_shape is None)
        ):
            return None
        L = math.sqrt((p_j[0] - p_i[0]) ** 2 + (p_j[1] - p_i[1]) ** 2 + (p_j[2] - p_i[2]) ** 2)
        if L <= 0.0:
            return None
        # ``member_force_at_t`` measures from the I-end (node_i), while ``t`` is
        # measured from the member's lower end.  When node_i is the upper end
        # (downward connectivity) the I-end frame runs top→bottom, so the
        # station position is mirrored (``1 − t``) and the reconstructed wrench
        # is negated to match the lower-side ``f_lo`` convention the cut mode
        # credits; upward connectivity (node_i is the lower end) needs neither.
        downward = p_i[2] > p_j[2]
        t_i = t if not downward else 1.0 - t
        n, vy, vz, tor, my, mz = member_force_at_t(
            local_f_i,
            span_loads or (),
            t_i,
            L,
            point_loads,
            displaced_shape,
            pdelta_shear=False,
        )
        vx, vy_ax, vz_ax = get_local_axes(
            np.array([p_j[0] - p_i[0], p_j[1] - p_i[1], p_j[2] - p_i[2]]), angle
        )
        rot = np.vstack([vx, vy_ax, vz_ax]).T  # local -> global
        # Force components are derived from the solved **global** I-end force
        # plus the global resultant of the loads between the I-end and the cut,
        # not from the local reconstruction alone: the global end force carries
        # the P-Δ chord correction a leaning column needs (its axial load acting
        # through the rotated chord), which the local frame drops.  The moment
        # stays on the reconstruction (transport + load + bow ``N·v``).
        if f_i is not None:
            load_res = np.array([n, vy, vz], dtype=float) - np.array(local_f_i[:3], dtype=float)
            f_g = np.array(f_i[:3], dtype=float) + rot @ load_res
        else:
            f_g = rot @ np.array([n, vy, vz])
        m_g = rot @ np.array([tor, my, mz])
        if downward:
            f_g = -f_g
            m_g = -m_g
        return (f_g[0], f_g[1], f_g[2], m_g[0], m_g[1], m_g[2])

    def _credit(level, point, force, crossing):
        """Add *force*, acting at *point*, about the level's reference point."""
        fx, fy, fz = force[0], force[1], force[2]
        dmx, dmy, dmz = lever_arm_moment(
            fx,
            fy,
            fz,
            point[0] - level["cx"],
            point[1] - level["cy"],
            point[2] - level["elevation"],
        )
        level["Fx"] += fx
        level["Fy"] += fy
        level["Fz"] += fz
        level["Mx"] += force[3] + dmx
        level["My"] += force[4] + dmy
        level["Mz"] += force[5] + dmz
        level["n_ends"] += 1
        if crossing:
            level["n_crossing"] += 1

    def _nearest_level(z):
        """Index of the level closest to elevation *z*."""
        best, best_dist = 0, float("inf")
        for i, elev in enumerate(level_elevs):
            if abs(z - elev) < best_dist:
                best, best_dist = i, abs(z - elev)
        return best

    # ── Sum each member at every level it reaches ─────────────────────
    t_tol = 1e-9
    for member in members:
        ni = member.get("node_i")
        nj = member.get("node_j")
        if ni not in node_xyz or nj not in node_xyz:
            continue
        p_i, p_j = node_xyz[ni], node_xyz[nj]
        dz_member = p_j[2] - p_i[2]
        if abs(dz_member) <= horizontal_tol:
            continue  # horizontal member — cannot contribute to a level profile
        f_i = member.get("f_i")
        f_j = member.get("f_j")
        if f_i is None and f_j is None:
            continue

        if mode == "end":
            li, lj = _nearest_level(p_i[2]), _nearest_level(p_j[2])
            if li == lj:
                continue
            for idx, point, force in ((li, p_i, f_i), (lj, p_j, f_j)):
                if force is not None:
                    _credit(acc[idx], point, force, False)
            continue

        # mode == "cut": the storey above each level.  A member contributes at
        # exactly the levels its span contains from below-to-above
        # (``z_lo <= z_c < z_hi``) — the level its lower end sits on, plus any
        # level it passes through with no node there.  Using only the *lower*
        # side matters: crediting a member's upper end as well would add a
        # delivered end force and a transmitted internal force for the same
        # member at the same level, and the two have opposite signs (they sum
        # to the level's applied load, which is zero for a self-equilibrated
        # case — the ``"end"`` mode's value).
        f_lo, p_lo, p_hi = (f_i, p_i, p_j) if p_i[2] <= p_j[2] else (f_j, p_j, p_i)
        span = p_hi[2] - p_lo[2]
        if f_lo is None:
            continue
        # Normalised clustering band: a level whose elevation lies within the
        # level-clustering band of the member's lower end is that end, not an
        # interior cut.  ``t_tol`` is the numerical-coincidence floor.
        t_band = max(band / span, t_tol)
        for level in acc:
            t = (level["elevation"] - p_lo[2]) / span
            if t < -t_band or t >= 1.0 - t_band:
                continue
            if t <= t_band:
                _credit(level, p_lo, f_lo, False)
                continue
            # Interior cut: evaluate the member's internal force at the cut.
            # With span loads recorded (and the local I-end force + section
            # angle available) the local interior force is reconstructed
            # exactly (P19 Option A) and rotated to global; otherwise fall back
            # to carrying the lower end force along the member (force constant,
            # moment linear).
            point = (
                p_lo[0] + t * (p_hi[0] - p_lo[0]),
                p_lo[1] + t * (p_hi[1] - p_lo[1]),
                level["elevation"],
            )
            interior = _reconstruct_member_force(member, p_i, p_j, t)
            if interior is not None:
                _credit(level, point, interior, True)
            else:
                _credit(
                    level,
                    point,
                    _transport(f_lo, point[0] - p_lo[0], point[1] - p_lo[1], point[2] - p_lo[2]),
                    True,
                )

    return acc


# ========================================================================
# Storey stability coefficient (P-Δ second-order screening)
# ========================================================================

#: Stability-coefficient (θ) thresholds — the story-drift sensitivity of the
#: lateral load-resisting system.  ``θ = P·Δ/(V·h)`` with ``P`` the
#: cumulative gravity load at and above the storey, ``Δ`` the storey drift
#: displacement, ``V`` the storey shear and ``h`` the storey height.  Below
#: the first threshold the second-order (P-Δ) effect is negligible; above the
#: second a rigorous second-order analysis is required; above the third
#: (FEMA 356's linear-procedure ``θ_max``) the structure is potentially
#: unstable.  These match the ETABS/SAP checklists in ``docs/``.
STABILITY_COEFF_NEGLIGIBLE = 0.10
STABILITY_COEFF_AMPLIFY = 0.25
STABILITY_COEFF_UNSTABLE = 0.33


@dataclass
class StoreyStability:
    """Stability-coefficient result for one storey.

    Attributes:
        storey: Storey name.
        elevation: Storey Z coordinate of the upper level.
        theta: Stability coefficient ``θ = P·Δ/(V·h)`` (dimensionless).
        p_above: Cumulative gravity load at and above the storey (``P``).
        drift: Storey drift displacement (``Δ``).
        shear: Storey shear magnitude (``V``).
        height: Storey height (``h``).
        verdict: ``"negligible"``, ``"amplify"``, ``"second-order"`` or
            ``"unstable"`` — see :func:`stability_verdict`.
    """

    storey: str
    elevation: float
    theta: float
    p_above: float
    drift: float
    shear: float
    height: float
    verdict: str


def storey_stability_coefficient(
    p_above: float, drift: float, shear: float, height: float
) -> float:
    """Second-order stability coefficient ``θ = P·Δ/(V·h)`` for one storey.

    A **first-order estimate** of the second-order (P-Δ) effect, computed
    from first-order results — a screening flag, not a substitute for a P-Δ
    analysis.  ``θ`` is the ratio of the P-Δ overturning demand (``P·Δ``) to
    the shear restoring demand (``V·h``); as ``θ → 1`` the storey's
    P-Δ-reduced lateral stiffness ``K·(1 − θ)`` vanishes — the elastic
    sidesway instability (``θ ≈ P/P_cr``).

    Args:
        p_above: Cumulative vertical (gravity) load at and above the storey,
            in model force units.
        drift: Storey drift displacement ``Δ``, in model length units (the
            inter-storey drift *ratio* times the storey height).
        shear: Storey shear magnitude ``V``, in model force units.
        height: Storey height ``h``, in model length units.

    Returns:
        The dimensionless stability coefficient, or ``float("inf")`` when
        ``V`` or ``h`` is not positive (a zero denominator — unbounded, not
        "stable").  A zero drift gives ``θ = 0`` for positive ``V``/``h``.
    """
    if shear <= 0.0 or height <= 0.0:
        return float("inf")
    # The coefficient uses the drift magnitude so screening is independent of
    # the drift direction; the signed drift is kept by the caller when a
    # report needs its direction.
    return p_above * abs(drift) / (shear * height)


def stability_verdict(theta: float) -> str:
    """Classify a stability coefficient into a code-style verdict.

    Args:
        theta: The stability coefficient (see
            :func:`storey_stability_coefficient`).

    Returns:
        ``"negligible"`` (``θ ≤ 0.10``), ``"amplify"``
        (``0.10 < θ ≤ 0.25``), ``"second-order"`` (``0.25 < θ ≤ 0.33``) or
        ``"unstable"`` (``θ > 0.33``).
    """
    if theta <= STABILITY_COEFF_NEGLIGIBLE:
        return "negligible"
    if theta <= STABILITY_COEFF_AMPLIFY:
        return "amplify"
    if theta <= STABILITY_COEFF_UNSTABLE:
        return "second-order"
    return "unstable"


def storey_stability_coefficients(
    storeys,
    drift_ratios,
    shears,
    heights,
    gravity_above,
    *,
    elevations=None,
):
    """Assemble per-storey :class:`StoreyStability` results.

    Converts each drift *ratio* to a drift displacement ``Δ = ratio · h`` and
    delegates to :func:`storey_stability_coefficient`.  In ratio form the
    height cancels (``θ = P·ratio/V``), so *heights* only contributes the
    reported :attr:`StoreyStability.height` / the ``Δ`` shown.

    Args:
        storeys: Storey names, one per storey above the base (order is
            preserved).
        drift_ratios: Inter-storey drift *ratios* (``Δ/h``), one per storey.
        shears: Storey shear magnitudes (``V``), one per storey.
        heights: Storey heights (``h``), one per storey.
        gravity_above: Cumulative gravity load at and above each storey
            (``P``), one per storey — the total **above** the cut, not at it.
        elevations: Optional storey elevations (upper level), one per storey;
            ``0.0`` is used when absent.

    Returns:
        A :class:`StoreyStability` per storey, in the same order.

    Raises:
        ValueError: When the sequence lengths differ.
    """
    n = len(storeys)
    if not (len(drift_ratios) == len(shears) == len(heights) == len(gravity_above) == n):
        raise ValueError(
            "storey_stability_coefficients requires equal-length storeys, "
            "drift_ratios, shears, heights and gravity_above sequences"
        )
    if elevations is not None and len(elevations) != n:
        raise ValueError("elevations must match the number of storeys")
    if elevations is None:
        elevations = [0.0] * n
    results = []
    for storey, ratio, shear, height, p_above, elev in zip(
        storeys, drift_ratios, shears, heights, gravity_above, elevations
    ):
        drift = ratio * height
        theta = storey_stability_coefficient(p_above, drift, shear, height)
        results.append(
            StoreyStability(
                storey=storey,
                elevation=float(elev),
                theta=theta,
                p_above=float(p_above),
                drift=float(drift),
                shear=float(shear),
                height=float(height),
                verdict=stability_verdict(theta),
            )
        )
    return results


# ========================================================================
# Storey response helpers — extracted from project_a reports
# ========================================================================


def resultant_shear(br: dict) -> float:
    """Resultant horizontal shear from a reactions dict."""
    return math.sqrt((br.get("Fx", 0) or 0) ** 2 + (br.get("Fy", 0) or 0) ** 2)


def resultant_moment(
    br: dict, shear_fx: float = 0.0, shear_fy: float = 0.0, cz: float = 0.0, min_z: float = 0.0
) -> float:
    """Resultant horizontal moment about the BASE (z=min_z).

    ``df_linear`` reports moments about the BB centroid (cz).
    Convert to base reference: M_base = M_centroid + V × (cz - z_base)
    """
    mx = br.get("Mx", 0) or 0
    my = br.get("My", 0) or 0
    mx_base = mx + shear_fy * (cz - min_z)
    my_base = my + shear_fx * (cz - min_z)
    return math.sqrt(mx_base**2 + my_base**2)


def build_storey_table(
    elev_col: str,
    data_dict: dict,
    min_z: float = 0.0,
    base_rxns: dict = None,
    total_height: float = 1.0,
    base_val: str = "",
    _resultant_shear_fn=None,
    _resultant_moment_fn=None,
) -> pd.DataFrame:
    """Build a storey-level table with an appended Base row.

    Merges per-case DataFrames from *data_dict* on ``["Storey", elev_col]``,
    then inserts a ``"Base"`` row at *min_z* using the base reactions.

    Args:
        elev_col: Column name for elevation.
        data_dict: ``{case_name: pd.DataFrame}``.
        min_z: Base elevation for the inserted row.
        base_rxns: Optional ``{case_name: {"Fx": ..., "Fy": ..., "Mx":
            ..., "My": ...}}``.
        total_height: Total building height, used for moment fallback.
        base_val: ``"shear"`` or ``"moment"``.  Empty for
            displacement/drift.
        _resultant_shear_fn: Function reference (injected so call sites
            can pass their own).
        _resultant_moment_fn: Function reference (injected so call sites
            can pass their own).
    """
    import pandas as pd

    if base_rxns is None:
        base_rxns = {}
    if _resultant_shear_fn is None:
        _resultant_shear_fn = resultant_shear
    if _resultant_moment_fn is None:
        _resultant_moment_fn = resultant_moment

    if not data_dict:
        return pd.DataFrame()
    items = list(data_dict.items())
    df = items[0][1].copy()
    for k, df_k in items[1:]:
        df = df.merge(df_k, on=["Storey", elev_col], how="outer")
    base_row: dict = {"Storey": "Base", elev_col: min_z}
    for c in df.columns:
        if c not in ("Storey", elev_col):
            br = base_rxns.get(c, {})
            if base_val == "shear":
                base_row[c] = round(_resultant_shear_fn(br), 1)
            elif base_val == "moment":
                fx_b = br.get("Fx", 0) or 0
                fy_b = br.get("Fy", 0) or 0
                brm = _resultant_moment_fn(br, shear_fx=fx_b, shear_fy=fy_b)
                if brm < 1e-3:
                    brm = _resultant_shear_fn(br) * 0.7 * total_height
                base_row[c] = round(brm, 1)
            else:
                base_row[c] = 0.0
    df = pd.concat([pd.DataFrame([base_row]), df], ignore_index=True)
    return df.sort_values(elev_col).reset_index(drop=True)


def compute_linear_storey_responses(
    md,
    mesh_model,
    stories,
    linear_cfg,
    df_linear,
    modal_result,
    T_spec,
    Sa_spec,
    n_modes=12,
    damping: float = 0.05,
    rigid_body_fit_threshold: float = 0.05,
) -> dict[str, pd.DataFrame]:
    """Compute storey-level displacements, drifts, shears, and moments.

    See :func:`project_a_report.compute_linear_storey_responses` for
    full documentation — the logic is identical but uses the shared
    *mesh_model* instead of creating new builders per case.

    Args:
        damping: Damping ratio used for the storey response-spectrum
            displacement combination (CQC).  Kept consistent with the
            primary RS analysis damping via ``generate_report()``.

    Examples:
        >>> from fea_toolkit.model.storey_response import compute_linear_storey_responses
        >>> tables = compute_linear_storey_responses(
        ...     md, mesh, stories, linear_cfg, df_linear, modal_result,
        ...     T_spec, Sa_spec,
        ... )
        >>> tables["df_shear"]  # per-case storey shear table
    """
    config = {"element_type": "elasticBeamColumn", "verbose": False}
    modal = modal_result["modal"]

    all_disp: dict[str, pd.DataFrame] = {}
    all_drift: dict[str, pd.DataFrame] = {}
    all_shear: dict[str, pd.DataFrame] = {}
    all_moment: dict[str, pd.DataFrame] = {}

    lateral_static = []
    wind_keys = ("Wind", "QUAKE", "Quake", "quake")
    for entry in linear_cfg.get("cases", []):
        pats = {}
        cname = ""
        if isinstance(entry, str):
            cname = entry
            lc = md.load_cases.get(cname)
            if lc is None:
                continue
            pats = patterns_from_case(lc)
        elif isinstance(entry, dict):
            cname = next(iter(entry.keys()))
            pats = entry[cname]
        if not any(kw in cname for kw in wind_keys):
            continue
        lateral_static.append((cname, pats))

    min_z = min(nd.z for nd in md.nodes.values())
    max_z = max(nd.z for nd in md.nodes.values())
    total_height = max_z - min_z

    base_rxns: dict[str, dict] = {}
    if df_linear is not None and not df_linear.empty:
        for _, row in df_linear.iterrows():
            cname = row["Case"]
            key = cname.replace(" ", "_")
            base_rxns[key] = {
                "Fx": row.get("Fx", 0) or 0,
                "Fy": row.get("Fy", 0) or 0,
                "Fz": row.get("Fz", 0) or 0,
                "Mx": row.get("Mx", 0) or 0,
                "My": row.get("My", 0) or 0,
                "Mz": row.get("Mz", 0) or 0,
            }

    all_zs = [nd.z for nd in md.nodes.values()]
    cz = (min(all_zs) + max(all_zs)) * 0.5

    # (resultant_shear, resultant_moment, build_storey_table
    #  imported from fea_toolkit.model.storey_response)
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    # --- Static cases -------------------------------------------------
    for cname, pats in lateral_static:
        key = cname.replace(" ", "_")
        ab = AnalysisBuilder(mesh_model, config)
        try:
            results = ab.run_static_analysis(pattern_scales=pats, extract_reactions=True)
            ndisp = results.get("nodal_displacements", {})

            node_ux = {nid: ndisp.get(nid, (0, 0, 0))[0] for nid, nd in md.nodes.items()}
            node_uy = {nid: ndisp.get(nid, (0, 0, 0))[1] for nid, nd in md.nodes.items()}

            df_rb = storey_displacements(md, stories, node_ux, node_uy)
            assign = assign_nodes_to_storeys(md, stories, 0.5)
            peak_per_storey = {}
            for s in stories:
                nids = assign.get(s.name, [])
                hyps = []
                for nid in nids:
                    nd = md.nodes.get(nid)
                    if nd is None:
                        continue
                    d = ndisp.get(nid)
                    if d is None:
                        continue
                    hyps.append(math.hypot(d[0], d[1]))
                peak_per_storey[s.name] = max(hyps) if hyps else 0.0

            disp_rows = []
            drift_rows = []
            for _, row in df_rb.iterrows():
                peak = peak_per_storey.get(row["Storey"], 0.0)
                if peak > 1e-12 and row["RMS_residual"] > rigid_body_fit_threshold * peak:
                    storey_disp = peak
                else:
                    storey_disp = row["Peak_disp"]
                disp_rows.append(
                    {
                        "Storey": row["Storey"],
                        "Elevation": row["Elevation"],
                        key: round(storey_disp, 4),
                    }
                )
                h = row["Elevation"] - min_z
                if h > 1e-12:
                    drift_rows.append(
                        {
                            "Storey": row["Storey"],
                            "Elevation (m)": row["Elevation"],
                            key: round(abs(storey_disp) / h, 6),
                        }
                    )

            if disp_rows:
                all_disp[key] = pd.DataFrame(disp_rows)
            if drift_rows:
                all_drift[key] = pd.DataFrame(drift_rows)
        except Exception as e:
            logger.warning("Storey response for %s failed: %s", cname, e)

    # --- RS cases via modal shapes -----------------------------------
    if T_spec and Sa_spec and len(T_spec) > 1:

        def _spectrum_func(T):
            return float(np.interp(T, T_spec, Sa_spec))

        periods = modal.get("periods", [])
        eigenvalues = modal.get("eigenvalues", [])
        n_avail = min(n_modes, len(periods))

        for rs_dir in ["X", "Y"]:
            key = "RS-" + rs_dir
            ab = AnalysisBuilder(mesh_model, config)
            ab.build_domain()
            ab.compute_seismic_masses()
            try:
                ab.run_modal_analysis(num_modes=n_avail, print_results=False)
                rs_disp = ab.compute_rs_nodal_displacements(
                    num_modes=n_avail,
                    modal_periods=periods,
                    eigenvalues=eigenvalues,
                    spectrum_func=_spectrum_func,
                    direction=rs_dir,
                    damping_ratio=damping,
                )
                if rs_disp:
                    assign = assign_nodes_to_storeys(md, stories, 0.5)
                    d_rows = []
                    dr_rows = []
                    for s in stories:
                        nids = assign.get(s.name, [])
                        hyps = []
                        for nid in nids:
                            nd = md.nodes.get(nid)
                            if nd is None:
                                continue
                            d = rs_disp.get(nd.node_tag)
                            if d is None:
                                continue
                            hyps.append(math.hypot(d[0], d[1]))
                        if hyps:
                            peak_disp = max(hyps)
                            d_rows.append(
                                {
                                    "Storey": s.name,
                                    "Elevation": s.elevation,
                                    key: round(peak_disp, 4),
                                }
                            )
                            h = s.elevation - min_z
                            if h > 1e-12:
                                dr_rows.append(
                                    {
                                        "Storey": s.name,
                                        "Elevation (m)": s.elevation,
                                        key: round(abs(peak_disp) / h, 6),
                                    }
                                )
                    if d_rows:
                        all_disp[key] = pd.DataFrame(d_rows)
                    if dr_rows:
                        all_drift[key] = pd.DataFrame(dr_rows)
            except Exception as e:
                logger.warning("Storey response for %s failed: %s", key, e)

    # --- Shear / moment from trapezoidal load -------------------------
    H = total_height
    if H <= 0:
        return {
            "df_disp": pd.DataFrame(),
            "df_drift": pd.DataFrame(),
            "df_shear": all_shear if isinstance(all_shear, pd.DataFrame) else pd.DataFrame(),
            "df_moment": all_moment if isinstance(all_moment, pd.DataFrame) else pd.DataFrame(),
        }
    lateral_keys = {"Wind", "RS-", "RS_"}
    for key, br in base_rxns.items():
        if not any(kw in key for kw in lateral_keys):
            continue
        br_shear = resultant_shear(br)
        fx = br.get("Fx", 0) or 0
        fy = br.get("Fy", 0) or 0
        br_moment = resultant_moment(br, shear_fx=fx, shear_fy=fy, cz=cz, min_z=min_z)
        if br_shear < 1e-6 and br_moment < 1e-6:
            continue
        if br_moment < 1e-3 and br_shear >= 1e-3:
            br_moment = br_shear * 0.7 * H

        w_sum = 2.0 * br_shear / H
        w1_plus_w0 = 6.0 * br_moment / H**2
        w1 = w1_plus_w0 - w_sum
        w0 = w_sum - w1

        sh_rows = []
        mo_rows = []
        for s in stories:
            z = s.elevation - min_z
            Vz = br_shear - w0 * z - (w1 - w0) * z**2 / (2.0 * H)
            Mz = br_moment - br_shear * z + w0 * z**2 / 2.0 + (w1 - w0) * z**3 / (6.0 * H)
            sh_rows.append({"Storey": s.name, "Elevation": s.elevation, key: round(Vz, 1)})
            mo_rows.append({"Storey": s.name, "Elevation": s.elevation, key: round(Mz, 1)})
        if br_shear >= 1e-6:
            all_shear[key] = pd.DataFrame(sh_rows)
        if br_moment >= 1e-6:
            all_moment[key] = pd.DataFrame(mo_rows)

    df_disp_out = (
        build_storey_table(
            "Elevation", all_disp, min_z=min_z, base_rxns=base_rxns, total_height=total_height
        )
        if all_disp
        else pd.DataFrame()
    )
    df_drift_out = (
        build_storey_table(
            "Elevation (m)", all_drift, min_z=min_z, base_rxns=base_rxns, total_height=total_height
        )
        if all_drift
        else pd.DataFrame()
    )
    df_shear_out = (
        build_storey_table(
            "Elevation",
            all_shear,
            min_z=min_z,
            base_rxns=base_rxns,
            total_height=total_height,
            base_val="shear",
            _resultant_shear_fn=resultant_shear,
        )
        if all_shear
        else pd.DataFrame()
    )
    df_moment_out = (
        build_storey_table(
            "Elevation",
            all_moment,
            min_z=min_z,
            base_rxns=base_rxns,
            total_height=total_height,
            base_val="moment",
            _resultant_shear_fn=resultant_shear,
            _resultant_moment_fn=resultant_moment,
        )
        if all_moment
        else pd.DataFrame()
    )

    return {
        "df_disp": df_disp_out,
        "df_drift": df_drift_out,
        "df_shear": df_shear_out,
        "df_moment": df_moment_out,
    }


# ========================================================================
# Shell sectional-average grouping (wall DCR basis)
# ========================================================================


def group_shell_forces_by_section(
    shell_sap_ids: Sequence[str],
    shell_parent_sap_id: Sequence[str],
    shell_Nxy: np.ndarray,
    shell_Ny: np.ndarray,
    step_idx: int,
) -> pd.DataFrame:
    """Average shell membrane resultants by parent / row-band section.

    Groups shell elements by their **parent SAP ID** taken from the NPZ
    ``shell_parent_sap_id`` array (authoritative -- never parsed from the
    element name), then subdivides each parent's children into
    horizontal row bands using the child naming suffix
    ``{parent}_sub_{row}_{col}`` where the suffix is present.
    Unparented shells form their own single-element section.

    This provides the member-level basis for wall DCR checks (e.g. GB
    50010 in-plane shear tau = Nxy/t): element-peak Nxy in meshed walls
    can exceed the parent-row sectional average by 1.3-2.6x (Project B
    building, see docs/_pending_work.md Sessions G/H/I).  Averaging
    Nxy/Ny over the section band before forming the DCR gives the
    engineering member-level demand.

    Args:
        shell_sap_ids: Shell SAP IDs in recorded order
            (``pushover/{dir}/shell_sap_id``).
        shell_parent_sap_id: Per-shell parent SAP ID (NPZ
            ``shell_parent_sap_id`` geometry array), ``""`` for
            unparented shells.
        shell_Nxy: Per-step in-plane shear resultants, shape
            ``(N_step, N_shell)``.
        shell_Ny: Per-step vertical membrane resultants, shape
            ``(N_step, N_shell)``.
        step_idx: Step index into the result arrays (e.g. the
            performance point).

    Returns:
        DataFrame with one row per (parent, row-band) section and
        columns ``section``, ``parent``, ``row``, ``n_subs``,
        ``Nxy_avg``, ``Ny_avg``.  Section labels are
        ``{parent}_section_{row}`` for banded children, the bare parent
        ID for whole-parent sections, and the SAP ID for unparented
        shells.

    Raises:
        ValueError: If ``shell_sap_ids`` and ``shell_parent_sap_id``
            differ in length, or if a child ID carries the
            ``{parent}_sub_`` prefix with a malformed suffix (anything
            other than exactly ``{row}_{col}``).

    Examples:
        >>> from fea_toolkit.model.storey_response import group_shell_forces_by_section
        >>> df = group_shell_forces_by_section(
        ...     shell_sap_ids, shell_parent_sap_id, shell_Nxy, shell_Ny, step_idx
        ... )
        >>> df["Nxy_avg"].max()  # peak sectional-average shear
    """
    if len(shell_sap_ids) != len(shell_parent_sap_id):
        raise ValueError("shell_sap_ids and shell_parent_sap_id must have equal length")
    if len(shell_sap_ids) == 0:
        return pd.DataFrame(columns=["section", "parent", "row", "n_subs", "Nxy_avg", "Ny_avg"])

    # Validate the response arrays before indexing: both must be 2-D
    # with shape ``(N_step, len(shell_sap_ids))`` and ``step_idx`` must
    # lie within the available step range.
    for arr_name, arr in (("shell_Nxy", shell_Nxy), ("shell_Ny", shell_Ny)):
        if not isinstance(arr, np.ndarray) or arr.ndim != 2:
            raise ValueError(
                f"{arr_name} must be a 2-D array of shape "
                f"(N_step, {len(shell_sap_ids)}); got "
                f"{getattr(arr, 'shape', type(arr).__name__)}."
            )
        if arr.shape[1] != len(shell_sap_ids):
            raise ValueError(
                f"{arr_name} second dimension must equal the number of shell "
                f"IDs ({len(shell_sap_ids)}); got shape {arr.shape}."
            )
    n_steps = shell_Nxy.shape[0]
    if shell_Ny.shape[0] != n_steps:
        raise ValueError(
            f"shell_Nxy and shell_Ny must share the same step count; "
            f"got {shell_Nxy.shape} vs {shell_Ny.shape}."
        )
    if not (0 <= step_idx < n_steps):
        raise ValueError(f"step_idx={step_idx} is out of range for {n_steps} available steps.")

    groups: dict[tuple[str, str, str], list[int]] = {}
    order: list[tuple[str, str, str]] = []
    for j, (sid_raw, pid_raw) in enumerate(zip(shell_sap_ids, shell_parent_sap_id)):
        sid = str(sid_raw)
        pid = str(pid_raw)
        if pid:
            # Row band from child suffix ``_sub_{row}_{col}`` -- only
            # when the prefix before ``_sub_`` actually matches the
            # parent.  Children without the suffix (e.g. the wall-slab
            # ``{sid}_wi_sub_{j}_{i}`` naming, which carries a ``_wi_``
            # marker) collapse to a whole-parent section.
            row = ""
            suffix = sid.removeprefix(f"{pid}_sub_")
            if suffix != sid:
                # Child ID matches the ``{parent}_sub_`` prefix: the
                # suffix must be exactly ``{row}_{col}`` (two non-empty
                # parts, e.g. ``2_5``).  Anything else indicates a
                # malformed or unexpected child ID, so fail loudly
                # rather than silently collapsing into the wrong row
                # band (the mesher always emits ``{aid}_sub_{j}_{i}``).
                parts = suffix.split("_")
                if len(parts) != 2 or not all(parts):
                    raise ValueError(
                        f"shell '{sid}' with parent '{pid}' has a malformed "
                        f"child suffix '{suffix}'; expected "
                        f"{{parent}}_sub_{{row}}_{{col}}."
                    )
                row = parts[0]
            section = f"{pid}_section_{row}" if row else pid
            key = (section, pid, row)
        else:
            key = (sid, "", "")
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(j)

    rows = []
    for section, parent, row in order:
        idxs = groups[(section, parent, row)]
        rows.append(
            {
                "section": section,
                "parent": parent,
                "row": row,
                "n_subs": len(idxs),
                "Nxy_avg": float(np.nanmean(shell_Nxy[step_idx, idxs])),
                "Ny_avg": float(np.nanmean(shell_Ny[step_idx, idxs])),
            }
        )
    return pd.DataFrame(rows)
