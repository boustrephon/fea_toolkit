"""
Routines for section analysis of Reinforced Concrete
It is called from the code-specific libraries to generate NMM curves
It is intended to function under both Python 3.6 and IronPython 2.7
NB The numba library is not available under IronPython
"""

import math
import operator

# from pySectionAnalysis.src import geom
# from pySectionAnalysis.src import vec3d
from . import geom, vec3d

"""
try:
    from numba import jit, njit, vectorize, int32, float64, float32
except ImportError:
    def jit(*args, **kwargs):
        def wrapper(func):
            return func
        return wrapper
    def njit(*args, **kwargs):
        def wrapper(func):
            return func
        return wrapper
    def vectorize(*args, **kwargs):
        def wrapper(func):
            return func
        return wrapper
"""


def test():
    return "section_analysis test worked"


def nmm_curves(
    sec_geom_mat,
    bar_geom_mat,
    nmm_strain_func,
    mbal_strain_func,
    n_ang=36,
    n_slices=15,
    dev_tol=0.005,
    max_l=0.4,
    debug=False,
):
    """Generates NMM curves as

    Note: this is intended to be independent of code
    It is called by HK_nmm, and by ec_conc

    Args:
        sec_geom_mat (_type_): a tuple of section definition (sec) and section material (smat)
        bar_geom_mat (_type_): a tuple of reinforcement definition (bar) and reinforcement material (bmat)
        nmm_strain_func (_type_): should be a function of geometry only (x1, x2, x3, x4) and should return a function of x and mu.
        mbal_strain_func (_type_): returns a function of one variable (x)
        n_ang (int, optional): the number of angles that are analysed. Defaults to 36.
        n_slices (int, optional): the number of slices that the section is cut into each time. Defaults to 15.
        dev_tol (float, optional): Deviation tolerance for the adaptive surface sampler. Defaults to 0.005.
        max_l (float, optional): Maximum segment length for the adaptive surface sampler. Defaults to 0.4.
        debug (bool, optional): Debugging flag. Defaults to False.

    Returns:
        _type_: Tuple containing mu_data_list & NMM_data_list
    """

    mu_data_list = []
    NMM_data_list = []
    messages = []

    sec, concrete_stress_func = sec_geom_mat
    bar, bar_stress_func = bar_geom_mat

    for i in range(int(n_ang)):
        ang = 2 * math.pi / n_ang * i

        # Rotate bars and section
        if ang == 0:  # No need to change
            bar_r = bar
            sec_r = sec
            sec_rc = geom.perim_area_centroid(list(sec))
        else:
            bar_r = geom.areas_rotate(bar, ang)
            sec_r = geom.perim_rotate(sec, ang)
            sec_rc = geom.perim_area_centroid(list(sec_r))

        ((r_x_min, r_y_min), (r_x_max, r_y_max)) = geom.areas_bbox(bar_r)
        ((s_x_min, s_y_min), (s_x_max, s_y_max)) = geom.perim_bbox(sec_r)

        r_slice = (r_y_max - r_y_min) / n_slices
        s_slice = (s_y_max - s_y_min) / n_slices
        if debug:
            messages.append(f"r_slice: {r_slice},  s_slice: {s_slice}")
            print(messages)

        x1, x2, x3, x4 = s_y_min, r_y_min, r_y_max, s_y_max

        e_func = nmm_strain_func(x1, x2, x3, x4)  # returns a function of x and optional mu
        bal_func = mbal_strain_func(x1, x2, x3, x4)  # returns a function of x

        bar_rs = bar_r if len(bar_r) < n_slices else geom.area_slice(bar_r, s_slice)
        sec_rs = geom.perim_slice(sec_r, e=s_slice)
        sec_rsc = [geom.perim_area_centroid(list(a)) for a in sec_rs]

        mu_NMM_data = nmm_slice(
            (sec_rsc, concrete_stress_func),
            (bar_rs, bar_stress_func),
            e_func,
            bal_func,
            dev_tol=dev_tol,
            max_l=max_l,
        )
        mu_data, NMM_data = zip(*mu_NMM_data)
        NMM_data_list.append([vec3d.rot_x(pt, -ang) for pt in NMM_data])
        mu_data_list.append(mu_data)

    return mu_data_list, NMM_data_list


def nmm_slice(sec_geom_mat, bar_geom_mat, strain_func, bal_func, dev_tol=0.005, max_l=0.4):
    """Returns the NMM results for a section using a

    Notes:
        It is called by nmm_curves as:
            mu_data, NMM_data = nmm_slice((sec_rsc, smat), (bar_rs, bmat), e_func, bal_func)
        where:
            e_func = nmm_strain_func(x1, x2, x3, x4) # returns a function of x and mu
            bal_func = mbal_strain_func(x1, x2, x3, x4) # returns a function of x and mu
        and where:
            nmm_strain_func and mbal_strain_func are both generated from

    Args:
        sec_geom_mat (_type_): tuple of section geometry list of (x, y) pairs and stress function - returns stress when given strain
        bar_geom_mat (_type_): tuple of bar geometry (a, (x, y)) and stress function - returns stress when given strain
        strain_func (_type_): e.g. HKconc.nmm_strain_func - returns strain when given `x` and `mu`
        bal_func (_type_): e.g. HKconc.nmm_strain_func - returns strain when given `x` and unnecessary `mu`
        dev_tol (float, optional): deviation tolerance for the adaptive surface sampler. Defaults to 0.005.
        max_l (float, optional): maximum segment length for the adaptive surface sampler. Defaults to 0.4.

    Returns:
        _type_: _description_
    """
    sec, f_conc_stress = sec_geom_mat
    bar, f_rebar_stress = bar_geom_mat
    # print('sec', sec)
    # print('bar', bar)

    # mu_rng = [(float(i) / 20.0)**0.5 for i in range(21)]

    # Initialise containers for results
    R_nmm = []
    S_nmm = []
    N_nmm = []
    Y_nmm = []
    Z_nmm = []

    def scale_nmm(s, a, b, c):
        return (s * a, s * b, s * c)

    def nmm_func(mu, func=strain_func):
        # print('func:', func)
        R = [scale_nmm(a * f_rebar_stress(func(y, mu)), 1.0, x, y) for a, (x, y) in bar]
        S = [scale_nmm(a * f_conc_stress(func(y, mu)), 1.0, x, y) for a, (x, y) in sec]
        N = [scale_nmm(a * f_conc_stress(func(y, mu)), 1.0, x, y) for a, (x, y) in bar]
        R3 = [sum(x) for x in zip(*R)]
        S3 = [sum(x) for x in zip(*S)]
        N3 = [sum(x) for x in zip(*N)]
        # Y3 = [mu, (x + y) for x, y in zip(R3, S3)]
        Z3 = [(x + y - z) for x, y, z in zip(R3, S3, N3)]
        return (mu, Z3)  # returns a tuple of (mu, (N, My, Mz))

    Nmax = nmm_func(1.0, strain_func)
    Nmin = nmm_func(0.0, strain_func)
    Mbal = nmm_func(1.0, bal_func)  # note that the value of `mu` is not used
    # print('Nmax: {}\nNmin: {}\nNbal: {}'.format(Nmax, Nmin, Mbal))

    Nfac = 2.0 * (Nmax[1][0] - Nmin[1][0]) ** -1.0
    Mfac = 0.9 * (Mbal[1][2]) ** -1.0

    # print('N,M,M scales:', Nfac, Mfac, Mfac)
    NMM_data = geom.XYZgen(nmm_func, max_l=max_l, dev_tol=dev_tol, scale=(Nfac, Mfac, Mfac))

    # return results
    # print('\n=== NMM data=========\n')
    # for nmm in NMM_data:
    #    print(nmm)
    # print('=====================\n')

    return NMM_data


def PassFailFilter(utils, NM_results, util_limit=1.0):
    """When provided with a list of NM tuples, returns two tuples (a pass tuple and a fail tuple), each containing a tuple of a list of floats and a list of points.
    The cut-off between pass and fail is assumed to be 1.00, but as an option, the user can specify a different number

    Args:
        utils (_type_): _description_
        NM_results (_type_): _description_
        util_limit (float, optional): fail value. Defaults to 1.0.

    Returns:
        _type_: _description_
    """
    return (
        (
            [x for x in utils if x <= util_limit],
            [i for i, j in zip(NM_results, utils) if j <= util_limit],
        ),
        (
            [x for x in utils if x > util_limit],
            [i for i, j in zip(NM_results, utils) if j > util_limit],
        ),
    )


# ----- util function is defined with or without NumPy ------
def util(pts, ref_pts, verbose=False):
    """

    calculates utilisation of a set of points relative to a list of reference points
    by finding the closest match in the reference set to each point using cosine similarity
    and then calculating the utilisation as the ratio of the magnitudes.
    If 'verbose' is False, then it simply returns a list of utilisations
    If 'verbose' is True, it returns a list of tuplets of:
    (utilisation, maximum cosine similarity, index of matching reference points)
    It requires vector geometry functions. The lists of points must be flat lists,
    not lists of lists
    calculates utilisation based on matching points to surface points using cosine similarity.

    Plain Python is slower but more reliable. NumPy option is very fast, but
    requires the use of numpy and scipy.
    - import numpy as np
    - from scipy.spatial.distance import cdist

    Both branches return the same container: a list of utilisations when
    ``verbose`` is False, or a list of ``(utilisation, cosine, index)`` tuples
    when ``verbose`` is True.

    """
    try:
        import numpy as np
        from scipy.spatial.distance import cdist
    except ImportError:
        utils = []
        for pt in pts:
            # cos_sim3D or cos_sim from vec3d
            # mag3D or mag from vec3d
            max_idx, max_val = max(
                enumerate([vec3d.cos_sim(pt, spt, -1.0) for spt in ref_pts]),
                key=operator.itemgetter(1),
            )
            util = vec3d.mag(pt) / vec3d.mag(ref_pts[max_idx])
            if verbose == False:
                utils.append(util)
            else:
                utils.append((util, max_val, max_idx))
        return utils
    else:
        pts_arr = np.array(pts)
        ref_arr = np.array(ref_pts)
        # ``cdist(..., "cosine")`` is ``1 - cosine similarity``; argmax over the
        # similarity picks the closest reference per point (matching the
        # pure-Python branch's ``max`` over ``cos_sim``).
        similarity = 1.0 - cdist(ref_arr, pts_arr, "cosine")
        idx = np.argmax(similarity, axis=0)
        utils = np.linalg.norm(pts_arr, axis=1) / np.linalg.norm(ref_arr[idx], axis=1)
        if verbose:
            return [
                (float(u), float(c), int(i))
                for u, c, i in zip(utils, similarity[idx, np.arange(len(pts_arr))], idx)
            ]
        return [float(u) for u in utils]


# --------------------------------------------------


def deskew_reskew(curves, ptmin=None, ptmax=None):
    """Generates two functions - one to deskew (for the NMM curves, a list of lists)
    the second for reskewing (in case this is necessary on the same basis). Both require
    lists of lists as input and also generate them as outputs.
    The main purpose for this is to be able to have a function that deskews N,My,Mz vectors
    prior to calculating utilisations

    """
    pt1 = curves[0][0] if ptmin is None else ptmin
    pt2 = curves[0][-1] if ptmax is None else ptmax
    # pt0 = (0.5 * (pt1[0] + pt2[0]), 0.5 * (pt1[1] + pt2[1]), 0.5 * (pt1[2] + pt2[2]))
    x0 = 0.5 * (pt1[0] + pt2[0])

    def dy(mu):
        return (1 - mu) * pt1[1] + mu * pt2[1]

    def dz(mu):
        return (1 - mu) * pt1[2] + mu * pt2[2]

    def mu(x):
        return (x - pt1[0]) / (pt2[0] - pt1[0])

    def deskew(curves):
        return [[(x - x0, y - dy(mu(x)), z - dz(mu(x))) for x, y, z in curve] for curve in curves]

    def reskew(curves):
        return [
            [(x + x0, y + dy(mu(x + x0)), z + dz(mu(x + x0))) for x, y, z in curve]
            for curve in curves
        ]

    # return [[(x - x0, y - dy(mu(x)), z - dz(mu(x))) for x, y, z in curve] for curve in curves]
    return (deskew, reskew)


def deskewscale_reskewscale(curves, pkValues=None, recentre=True):
    """Generates two functions - one to deskew and normalise (for the NMM curves, a list of lists)
    the second for reskewing and rescaling / denormalising (in case this is necessary on the same basis).
    Both require lists of lists as input and also generate them as outputs. pkValues are tuplets containing
    six values: (xmin,y,z), (xmax,y,z), (x,ymin,z), (x,ymax,z), (x,y,zmin), (x,y,zmax).
    The main purpose for this is to be able to have a function that deskews and scales
    N,My,Mz vectors prior to calculating utilisations.
    The scaling is to generate a 3D shape that fits inside a 2x2x2 box centred on the origin.
    """
    if pkValues is None:
        pkValues = geom.bound_val_3D(sum(curves, []))
    if pkValues is not None:
        (
            (x_xmin, y_xmin, z_xmin),
            (x_xmax, y_xmax, z_xmax),
            (x_ymin, y_ymin, z_ymin),
            (x_ymax, y_ymax, z_ymax),
            (x_zmin, y_zmin, z_zmin),
            (x_zmax, y_zmax, z_zmax),
        ) = pkValues
    else:
        raise ValueError("pkValues is still None")
    sX = 2.0 / (x_xmax - x_xmin)
    sY = 2.0 / (y_ymax - y_ymin)
    sZ = 2.0 / (z_zmax - z_zmin)
    x0 = 0.5 * (x_xmin + x_xmax)

    # location of centroid for recentring
    rX = (x_xmax - x_xmin) / 2.0 if recentre else 0.0
    rY = (y_ymax - y_ymin) / 2.0 if recentre else 0.0
    rZ = (z_zmax - z_zmin) / 2.0 if recentre else 0.0

    def dy(mu):
        """y-axis deskewing function based on values at peak x, mu ranges from 0 to 1"""
        return (1 - mu) * y_xmin + mu * y_xmax  # y-values at top & bottom

    def dz(mu):
        """z-axis deskewing function based on values at peak x, mu ranges from 0 to 1"""
        return (1 - mu) * z_xmin + mu * z_xmax  # z-values at top & bottom

    def mu(x):
        """mu is a parameter based on position up the x-axis between xmin and xmax. It ranges from 0 to 1"""
        return (x - x_xmin) / (x_xmax - x_xmin)

    def deskew(curves):
        """returns deskewed and normalised coordinates"""
        return [
            [((x - x0) * sX, (y - dy(mu(x))) * sY, (z - dz(mu(x))) * sZ) for x, y, z in curve]
            for curve in curves
        ]

    def reskew(curves):
        """returns reskewed and denormalised coordinates based on the same parameters as the deskew function"""
        return [
            [
                (rX * x + x0, rY * y + dy(mu(rX * x + x0)), rZ * z + dz(mu(rX * x + x0)))
                for x, y, z in curve
            ]
            for curve in curves
        ]

    # return [[(x - x0, y - dy(mu(x)), z - dz(mu(x))) for x, y, z in curve] for curve in curves]
    return (deskew, reskew)


def util_deskew(pts, surface_pts, verbose=False):
    """returns a list of utilisation values based on matching points (a list) to surface points (a list of lists)
    using cosine similarity. Pts are assumed to be enumerable lists, arrays or tuples of 3D coordinates (floats)
    It requires vector geometry functions.
    It starts by deskewing and normalising to make the surface roughly spherical.

    If 'verbose' is False, then it simply returns a list of utilisations.
    If 'verbose' is True, it returns a list of tuplets of:
    (utilisation, maximum cosine similarity, index of matching reference points)
    """
    deskews, _ = deskewscale_reskewscale(surface_pts)
    spts_norm = deskews(surface_pts)
    pts_norm = sum(
        deskews([pts]), []
    )  # convert into list of lists for deskewing, then flatten to list
    return util(pts_norm, sum(spts_norm, []), verbose)


class NonAscendingListError(Exception):
    """Exception raised for errors in the input.

    Attributes:
        expression -- input expression in which the error occurred
        message -- explanation of the error
    """

    def __init__(self, expression, message):
        self.expression = expression
        self.message = message

    # def __str__(self):
    #    return self.msg


def isAscending(values):
    """Checks to see whether a numeric list is ascending monotonically"""
    a1 = values[0]
    for a2 in values[1:]:
        if a2 <= a1:
            return False
        a1 = a2
    return True


# @jit
def interp2(u, u0, u1, v0, v1):
    """Carries out 2D linear interpolation (and extrapolation)
    - u is the scalar value at which the 2D vector is to be evaluated
    - u0 and u1 are scalars associated with v0 and v1
    - v0 and v1 are 2D points
    The output is a 2D point based on a linear interpolation for scalar u between u0 and u1
    """
    k = (u - u0) / (u1 - u0)
    return [v0[0] + k * (v1[0] - v0[0]), v0[1] + k * (v1[1] - v0[1])]


# @jit
def interp3(u, u0, u1, v0, v1):
    """Carries out 3D linear interpolation (and extrapolation)
    - u is the scalar value at which the 2D vector is to be evaluated
    - u0 and u1 are scalars associated with v0 and v1
    - v0 and v1 are 3D points
    The output is a 3D point based on a linear interpolation for scalar u between u0 and u1
    """
    k = (u - u0) / (u1 - u0)
    return [v0[0] + k * (v1[0] - v0[0]), v0[1] + k * (v1[1] - v0[1]), v0[2] + k * (v1[2] - v0[2])]


def regularise(slicelst, veclst, i=1, extrap=False, ascending=True):
    """
    Takes sorted lists of values (slicelst) and 2D or 3D vectors (veclst) and regularises
    the vectors based on axis / component 'i' to match the values.

    Args:
        lst: will be sorted so that it is ascending.
        veclst: should be monotonically ascending for component 'i', unless "ascending is "False",
            in which case it should be monotonically descending for component "i"
        i: is the component that will be matched (0, 1 or 2)
        extrap: is whether extrapolation should be carried out
        ascending: is direction of vector list - if "True" then component "i" is assumed to be monotonically
            increasing, if "False" then it is assumed to be monotonically decreasing


    """
    if ascending:
        aa = list(zip(veclst[:-1], veclst[1:]))
    else:
        aa = list(zip(veclst[:0:-1], veclst[-2::-1]))

    if not isAscending([x[i] for x in veclst]):
        if ascending:
            raise NonAscendingListError(
                "Input Vector List",
                "Input vector list is not monotonically ascending in direction" + str(i),
            )
        else:
            raise NonAscendingListError(
                "Input Vector List",
                "Input vector list is not monotonically descending in direction" + str(i),
            )

    ss = sorted(slicelst)  # sorted in ascending order
    """
    def interp2(u, u0, u1, v0, v1):
        k = (u - u0) / (u1 - u0)
        return (v0[0] + k * (v1[0] - v0[0]), v0[1] + k * (v1[1] - v0[1]))
    def interp3(u, u0, u1, v0, v1):
        k = (u - u0) / (u1 - u0)
        return (v0[0] + k * (v1[0] - v0[0]), v0[1] + k * (v1[1] - v0[1]), v0[2] + k * (v1[2] - v0[2]))
    """
    f = interp2 if len(veclst[0]) == 2 else interp3

    aa = list(zip(veclst[:-1], veclst[1:]))
    ss = sorted(slicelst)  # sorted in ascending order
    a = aa.pop()
    s = ss.pop()
    out = []

    while True:
        if s > a[1][i]:
            if extrap:
                out.append(f(s, a[0][i], a[1][i], a[0], a[1]))
            if len(ss) > 0:
                s = ss.pop()
            else:
                break
        elif s < a[0][i]:
            if len(aa) > 0:
                a = aa.pop()
            else:
                if extrap:
                    out.append(f(s, a[0][i], a[1][i], a[0], a[1]))
                if len(ss) > 0:
                    s = ss.pop()
                else:
                    break
        else:  # elif s <= a[1] and s >= a[0]:
            out.append(f(s, a[0][i], a[1][i], a[0], a[1]))
            if len(ss) > 0:
                s = ss.pop()
            else:
                break
    return out[::-1]


def _util_ratio(pt_k, zmin, zmax):
    """Return ``pt_k / bound`` for the boundary sharing ``pt_k``'s sign.

    When the surface crosses zero (``zmin <= 0 <= zmax``) the utilisation is
    the ratio of the point to the boundary on the same side of the origin, so
    the result stays positive.  If that boundary is exactly zero the opposite
    boundary is used instead (only when it is itself nonzero), taken by
    magnitude so the ratio stays nonnegative; when neither boundary is usable
    the "no intersection" sentinel ``9999.9`` is returned rather than dividing
    by zero.
    """
    same = zmax if pt_k >= 0.0 else zmin
    other = zmin if pt_k >= 0.0 else zmax
    if same != 0.0:
        return pt_k / same
    if other != 0.0:
        return abs(pt_k) / abs(other)
    return 9999.9


# @njit
def xyz_util(NMM_pt, triangles, ax=2, verbose=False):
    """Returns single axis pass/fail, NMM utilisation, and z-value associated with intersection
    It can carry out the evaluation for all three axes, and can provide printed output for verbose = True
    NOTE: this is the preferred method of carrying out 3-axis utilisation checks

    Note: this function is not dependent on any external library and is faster than ones
        based on shapely and matplotlib

    Args:
        NMM_pt: 3D point in NMM space
        triangles: a list of lists containing three points each
            (NB you may need to flatten a deeper list by feeding `sum(triangles,[])` in place of `triangles`)
        ax: the third (flattened) axis, whose value is used in interpolation
        verbose: whether output information is printed to console

    Returns:
        A tuple containing:
            pf: pass/fail boolean
            u: utilization (a pure ratio not a percentage)
            zs: the list of z values which can help in debugging
    """
    axes = ("x-axis", "y-axis", "z-axis")
    i = (ax + 1) % 3
    j = (ax + 2) % 3
    k = ax
    pf = False
    zs = []
    for tri in triangles:
        _, _, _, _, z, b = geom.tri_intrp(NMM_pt, tri[:3], ax=ax)
        # a0, a1, a2, a3, z, b = geom.tri_intrp(NMM_pt, tri, ax = ax)
        # z, b = geom.tri_intrp(NMM_pt, tri[:3], ax = ax)_j
        if b:
            zs.append(z)
    if len(zs) > 1:
        zmax = max(zs)  # this seems to cause numba to fail
        zmin = min(zs)  # this seems to cause numba to fail
        pf = NMM_pt[k] <= zmax and NMM_pt[k] >= zmin if len(zs) == 2 else False
        u = (
            _util_ratio(NMM_pt[k], zmin, zmax)
            if zmin <= 0 <= zmax
            else min(NMM_pt[k] / zmax, NMM_pt[k] / zmin)
        )
        if pf and verbose:
            print(
                f"{axes[ax]}: Passes: Util = {100.0 * u:5.1f}%       {NMM_pt[k]:6.2g} is   between   {zmin:8.4g} & {zmax:8.4g}"
            )
        elif verbose:
            print(
                f"{axes[ax]}: Fails : Util = {100.0 * u:5.1f}%       {NMM_pt[k]:6.2g} is not between {zmin:8.4g} & {zmax:8.4g}"
            )
    else:
        u = 9999.9
        if verbose:
            print(f"{axes[ax]}: Fails : Util not available  {NMM_pt[k]:8.3g}")
    return pf, u, NMM_pt[k], sorted(zs)


def xyz_util3(NMM_pt, triangles, verbose: bool = False):
    """Returns a summary for all three directions

    Args:
        NMM_pt (_type_):  3D point in NMM space
        triangles (_type_): a list of lists containing three points each
            (NB you may need to flatten a deeper list by feeding `sum(triangles,[])` in place of `triangles`)
        verbose (bool, optional): _description_. Defaults to False.

    Returns:
        _type_: _description_
    """
    x = xyz_util(NMM_pt, triangles, 0, verbose)
    y = xyz_util(NMM_pt, triangles, 1, verbose)
    z = xyz_util(NMM_pt, triangles, 2, verbose)
    pf = x[0] and y[0] and z[0]
    u = max(x[1], y[1], z[1])
    return pf, (x[0], y[0], z[0]), u, (x[1], y[1], z[1])


# def xyz_utils(pts, surfs, ax = 2, verbose = False):
#     """Calculates utilisation values for a list of 3D NMM points
#     Note that `surfs` must be a list of lists or lists of points

#     Args:
#         pts (_type_):
#         surfs (_type_): a list of lists of points or lists of points
#         ax (int, optional): vertical axis direction by index. Defaults to 2.
#         verbose (bool, optional): _description_. Defaults to False.

#     Returns:
#         _type_: _description_
#     """
#     results = []
#     for pt in pts:
#         results.append(xyz_util(pt, surfs, ax = ax, verbose = verbose))

#     return results


def main():
    pass


if __name__ == "__main__":
    # execute only if run as a script
    main()
