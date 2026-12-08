"""A library of geometry functions related to structural section analysis

geometry - defines a section when combined with a material.
Basic definition is an area and two coordinates

2021-08-03 Added documentation
"""

import math

# from pySectionAnalysis.src import vec2d, vec3d
from . import vec2d, vec3d


def perim_slice(perim, ax=1, e=None, tol=0.000001):
    """Slices up any non-self-crossing closed polyline, splitting preferentially
    at the coordinates of vertices (using coordlist()) and subdividing
    between those coordinates according to a maximum spacing defined by
    the value e (float) (using the 'refinecoords()'' function).
    Methodology uses stacks and is aware when the next vertex defines a convex corner
    and is therefore able to reject the spaces between castellations.
    Inputs:
        perim - closed polyline defined by 2D points defined by tuples in a list
        ax - axis for first slice
        e  - maximum slice thickness
        tol - is the tolerance for rounding the coordinates
    Output:
        list of list of four points (defined by 2D tuples)
    Dependencies:
        - refine_coords
        - plane_interp
        - traps_build
        - mid_line
        - sort_by_mid
    """

    i = 1 if ax == 1 else 0
    k = 0 if i == 1 else 1
    # calculate the magnitude of the perimeter in the i-axis
    # d = max(a[i] for a in perim) - min(a[i] for a in perim)
    s = sorted(perim, key=lambda x: x[i])
    d = s[-1][i] - s[0][i]

    # round off the coordinates in the i-axis direction
    round_n = int(-round(math.log10(d * tol)))
    if i == 1:
        perim_rounded = [(x, round(y, round_n)) for x, y in perim]
    else:
        perim_rounded = [(round(x, round_n), y) for x, y in perim]

    # generate a unique list of i-coordinates
    raw_coords = sorted(set([n[i] for n in perim_rounded]))

    if e is None:
        coords = raw_coords
    else:  # further subdivide the coords in the axis direction
        coords = refine_coords(raw_coords, e)

    # create n-1 buckets (where n is the number of nodes)
    bkt = [[] for _ in range(len(coords) - 1)]
    pt1 = perim_rounded[0]
    j = coords.index(pt1[i])
    if j is None:
        return None
    else:
        for pt2 in perim_rounded[1:]:
            if pt2[i] == pt1[i]:  # i.e. horizontal line:
                j += 0  # - therefore do nothing
            elif pt2[i] > pt1[i]:  # sloping up
                while pt2[i] > coords[j + 1]:
                    pt3 = plane_interp((pt1, pt2), coords[j + 1], i, tol * d)
                    bkt[j].append((pt1, pt3))
                    pt1 = pt3
                    j += 1
                bkt[j].append((pt1, pt2))
                j += 1  # go forward
            else:  # sloping down
                while pt2[i] < coords[j - 1]:
                    pt3 = plane_interp((pt1, pt2), coords[j - 1], i, tol * d)
                    bkt[j - 1].append((pt1, pt3))
                    pt1 = pt3
                    j += -1
                bkt[j - 1].append((pt1, pt2))
                j -= 1  # go backward due to convex corner
            pt1 = pt2

    traps = []
    for linelist in bkt:
        traps += traps_build(sort_by_mid(linelist, k))

    return traps  #   turns line pairs into 4 point open polylines


def refine_coords(coords, e):
    """inserts equally spaced coordinates into a list based on a maximum spacing e (float)"""
    out = []
    n1 = coords[0]
    # print("e is ",e)
    for n2 in coords[1:]:
        out.append(n1)
        if abs(n2 - n1) > e and e > 0:
            steps = -(-abs(n2 - n1) // e)
            # print("steps: ",steps, type(steps),int(steps))
            out += list(map(lambda x: n1 + x * (n2 - n1) / steps, range(1, int(steps))))
        n1 = n2
    out.append(n2)
    return out


def plane_interp(line, coord, ax=1, e=0.001):
    """This function takes a line and splits
    it at a plane defined by a normal."""
    p1, p2 = line
    i = 1 if ax == 1 else 0
    #
    mu = 1.0 if p2[i] - p1[i] == 0.0 else (coord - p1[i]) / (p2[i] - p1[i])
    if mu > e and mu < 1 - e:
        return ((1 - mu) * p1[0] + mu * p2[0], (1 - mu) * p1[1] + mu * p2[1])
    else:
        return p2


def traps_build(linepairlist):
    """This assumes that the pairs are not crossing and are opposite directions
    Inputs:
        list of points defined as 2D tuples (in multiples of two points)
            e.g. [(x1,y1),(x2,y2),(x3,y3),(x4,y4), ...]
    Output:
        list of trapezoidal closed polylines defined as lists of points as 2D tuples
    """
    out = []
    if len(linepairlist) % 2 == 0:
        i = 2
        while i <= len(linepairlist):
            l1 = linepairlist[i - 2]
            l2 = linepairlist[i - 1]

            trap = [l1[0], l1[1], l2[0], l2[1], l1[0]]
            # print('trap' + i + ':', trap)
            out.append(trap)
            # out += trap
            i += 2
    # print('out', out)
    return out


def mid_line(line, ax=0):
    return 0.5 * (line[0][ax] + line[1][ax])


def sort_by_mid(lst, ax=0):
    j = 0 if ax == 0 else 1
    return sorted(lst, key=lambda x: mid_line(x, j))


# note that jit is actually slower!
def perim_area_centroid(perim):
    """Calculates the area and centroid of sections defined by
    closed 2D polylines (a list of 2D tuples -
    e.g. [(x1, y1), (x2, y2), ...]"""
    res = [0.0, 0.0, 0.0]
    x1, y1 = perim[0]
    # close the polyline if necessary
    if perim[0] != perim[-1]:
        perim.append(perim[0])
    for p2 in perim[1:]:
        x2, y2 = p2
        area = (x1 * y2 - x2 * y1) / 2.0
        res[0] += area
        res[1] += (x1 + x2) * area / 3.0
        res[2] += (y1 + y2) * area / 3.0
        x1, y1 = x2, y2
    return (0.0, (0.0, 0.0)) if res[0] == 0.0 else (res[0], (res[1] / res[0], res[2] / res[0]))


def perim_rotate(perim, ang):
    return [vec2d.rot_z(pt, ang) for pt in perim]


def perim_move(perim, v2d):
    return [vec2d.add(pt, v2d) for pt in perim]


def perim_translate(perim, v2d):
    """Moves all points in a perimeter (polyline)
    in the direction of vector v2d"""
    return [vec2d.translate(pt, v2d) for pt in perim]


def areas_centroid2(areas):
    """Returns an averaged area and centroid for a
    collection of (area, (cx, cy)) tuples.

    This uses list comprehension
    """
    # needs to return an area and x, y coordinates
    result = [(a, a * x, a * y) for a, (x, y) in areas]
    a, ax, ay = zip(*result)
    area_sum = sum(a)
    ax_sum = sum(ax)
    ay_sum = sum(ay)
    return area_sum, ax_sum / area_sum, ay_sum / area_sum


def areas_centroid(areas):
    """Returns an averaged area and centroid for a
    collection of (area, (cx, cy)) tuples.

    This uses for-loops...
    """
    # needs to return an area and x, y coordinates
    area_sum = 0
    ax_sum = 0
    ay_sum = 0
    for a, (x, y) in areas:
        area_sum += a
        ax_sum += a * x
        ay_sum += a * y
    return area_sum, (ax_sum / area_sum, ay_sum / area_sum)


def area_slice(areas, e, axis=1):
    """This gathers point areas into bins, which are
    then be averaged in each bin into lumped areas

    This is useful for combining multiple rebars in a
    2D cross-section into a few lumped areas for section
    strip analysis (default is axis = 1 for flexure
    about the perpendicular axis (axis 0) - i.e. strips
    distributed along axis 1.

    Args:
        areas: is a list of areas with their centroids
            i.e. a list of tuples of (area, (cx, cy))
        e (float): is a slicing dimension used to calculate
            the number of bins:
                n_bins = int(math.ceil((z_max - z_min) / e))
        axis (int): is the direction that the bins are
            distributed in (0 for x, 1 for y)

    Returns:
        returns a list of length of n_bins, each element of
        which is a list of (area, (cx, cy)) tuples
    """
    # needs to sort into groups and then average ()
    (x_min, y_min), (x_max, y_max) = areas_bbox(areas)
    z_min = y_min if axis else x_min
    z_max = y_max if axis else x_max
    #
    # x_in is a list of numbers
    # n_bins is how many bins to separate x into
    #

    n_bins = int(math.ceil((z_max - z_min) / e))
    #
    z = [[] for _ in range(n_bins)]  # creates empty bins

    z_unit = (z_max - z_min) / float(n_bins)  # recreates e...

    for a, c in areas:
        # compute the bin number for value c[axis]
        n = min(n_bins - 1, int((c[axis] - z_min) / z_unit))
        z[n].append([a, c])

    out = []
    for bin in z:
        if len(bin) > 0:
            # areas are combined into a single lumped area
            out.append(areas_centroid(bin))

    return [b for b in out if len(b) > 0]


def areas_rotate(area, ang):
    return [(a, vec2d.rotate(pt, ang)) for a, pt in area]


def areas_move(area, v2d):
    return [(a, vec2d.add(pt, v2d)) for a, pt in area]


def perim_bbox(perim):
    x_coords, y_coords = zip(*perim)
    return [(min(x_coords), min(y_coords)), (max(x_coords), max(y_coords))]


def areas_bbox(areas):
    """Returns bounding box information when provided with lists of tuples of
    areas & coordinates in the format of [(a1, (x1, y1)), (a2, (x2, y2))...]"""
    # _, coords = zip(*areas)
    # x_coords, y_coords = zip(*coords)
    # return [(min(x_coords), min(y_coords)), (max(x_coords), max(y_coords))]
    # print('x_min = ', areas[0][1][0])
    # print('x_max = ', areas[0][1][0])
    # print('y_min = ', areas[0][1][1])
    # print('y_max = ', areas[0][1][1])
    x_min = areas[0][1][0]
    x_max = areas[0][1][0]
    y_min = areas[0][1][1]
    y_max = areas[0][1][1]
    for a, (x, y) in areas[1:]:
        if x > x_max:
            x_max = x
        if x < x_min:
            x_min = x
        if y > y_max:
            y_max = y
        if y < y_min:
            y_min = y
    # print('[(x_min, y_min), (x_max, y_max)], result of areas_bbox')
    # print([(x_min, y_min), (x_max, y_max)])
    return [(x_min, y_min), (x_max, y_max)]


def bbox_add(bb1, bb2):
    #
    return [
        (min(bb1[0][0], bb2[0][0]), min(bb1[0][1], bb2[0][1])),
        (max(bb1[1][0], bb2[1][0]), max(bb1[1][1], bb2[1][1])),
    ]


def tri_intrp(pt0, triangle: list[list[float]], ax: int = 2, tol=0.000001):
    """Returns a tuple containing interpolation along the 'ax' axis based on 2D coordinates
    constructed from the remaining two coordinates:
    input:
        pt0 - the point for which triangulated values are to be interpolated
        triangle - an iterable containing 3D tuples
        ax - (default is z-axis = 2)
        tol - the tolerance is used in assessing whether the point is inside the triangle or not
    output - a tuple containing:
        a0 - the area of the triangle (defined by points pt1, pt2, pt3)
        a1 - the area of the triangle created by pt0 and pt2 & pt3
        a2 - the area of the triangle created by pt0 and pt3 & pt1
        a3 - the area of the triangle created by pt0 and pt1 & pt2
        z - the interpolated value of the coordinate corresponding to axis 'ax'
        b - whether pt0 is located withing the triangle (boolean)
    """
    i = (ax + 1) % 3
    j = (ax + 2) % 3
    k = ax
    # x0, y0, z0 = pt
    # x1, y1, z1 = pt1
    # x2, y2, z2 = pt2
    # x3, y3, z3 = pt3
    if len(triangle) == 3:
        pt1, pt2, pt3 = triangle
    elif len(triangle) == 4:
        pt1, pt2, pt3, pt4 = triangle
    else:
        print("triangle", triangle)
    a0 = 0.5 * ((pt2[i] - pt1[i]) * (pt3[j] - pt1[j]) - (pt2[j] - pt1[j]) * (pt3[i] - pt1[i]))
    a1 = 0.5 * ((pt2[i] - pt0[i]) * (pt3[j] - pt0[j]) - (pt2[j] - pt0[j]) * (pt3[i] - pt0[i]))
    a2 = 0.5 * ((pt3[i] - pt0[i]) * (pt1[j] - pt0[j]) - (pt3[j] - pt0[j]) * (pt1[i] - pt0[i]))
    a3 = 0.5 * ((pt1[i] - pt0[i]) * (pt2[j] - pt0[j]) - (pt1[j] - pt0[j]) * (pt2[i] - pt0[i]))
    z = (pt1[k] * a1 + pt2[k] * a2 + pt3[k] * a3) / a0
    b = (abs(a1) + abs(a2) + abs(a3)) / abs(a0) - 1.0 < tol
    return a0, a1, a2, a3, z, b


def tri_interp(pt, tri, ax=2):
    """returns the weighted ax-direction value based on values at the vertices of the triangle. It is assumed that the three coordinates describe a 2D geometry and that the spare coordinate is the value to be interpolated."""
    t1, t2, t3 = tri
    i = (ax + 1) % 3
    j = (ax + 2) % 3
    k = ax
    div = (t2[j] - t3[j]) * (t1[i] - t3[i]) + (t3[i] - t2[i]) * (t1[j] - t3[j])
    w_1 = ((t2[j] - t3[j]) * (pt[i] - t3[i]) + (t3[i] - t2[i]) * (pt[j] - t3[j])) / div
    w_2 = ((t3[j] - t1[j]) * (pt[i] - t3[i]) + (t1[i] - t3[i]) * (pt[j] - t3[j])) / div
    w_3 = 1.0 - w_1 - w_2
    return w_1 * t1[k] + w_2 * t2[k] + w_3 * t3[k]


mul2D = vec2d.mul
sub2D = vec2d.sub
dev2D = vec2d.dev


def XYgen(f, max_l, dev_tol, scale=(1.0, 1.0), tmin=0.0, tmax=1.0):
    """Returns 2D points (N, M) on a parametric curve (function f of a single parameter, t)
    that are spaced according to a max length of max_l and deviation
    tolerance of dev_tol.
    Note that function 'f' should return a tuple of the parameter and a
    2-tuple vector of XY. Scaling is applied to the numbers used in the
    testing, so max_l and dev_tol should be based on scaled values. The
    result will be a list of points for the parameter ranging between
    tmin and tmax.
    max_l   - a reasonable value would be 0.4
    dev_tol - a reasonable value would be 0.005
    scale -  a 2D tuple for dividing"""

    def dist2D(p1, p2):
        """returns the distance between two points"""
        return ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2) ** 0.5

    def mid_pt(p1, p2, h=0.5):
        """returns a point between the two points"""
        m = h * p1[0] + (1 - h) * p2[0]
        return (m, f(m))

    up = [(tmax, f(tmax))]  # tuple of parameter input 't' and the 2D results (x, y)
    down = [(tmin, f(tmin))]
    h = 0.5
    while len(up) > 0:
        m_pt = mid_pt(down[-1], up[-1], h)
        # print(len(up), m_pt)
        if (
            dist2D(mul2D(down[-1][1], scale), mul2D(up[-1][1], scale)) > max_l
            or abs(
                dev2D(
                    mul2D(sub2D(m_pt[1], down[-1][1]), scale),
                    mul2D(sub2D(up[-1][1], down[-1][1]), scale),
                )
            )
            > dev_tol
        ):
            up.append(m_pt)
        else:
            # look at adding bottom up point to down stack
            if dist2D(mul2D(down[-1][1], scale), mul2D(up[-1][1], scale)) > dev_tol:
                # if next point is close enough move up point to down stack
                down.append(up.pop())
                h = 0.5
            else:
                # if up point is too close to down, discard and shift mid-pt
                up.pop()
                h *= 0.5
    return down


## # Cannot use jit because it contains passed functions
def XYZgen(f, max_l=0.4, dev_tol=0.005, scale=(1.0, 1.0, 1.0), tmin=0.0, tmax=1.0):
    """Returns 3D points (N,My,Mz) on a parametric curve (function f of a parameter t) that are spaced according to a max length of max_l and deviation tolerance of dev_tol. Note that function 'f' should return a tuple of the parameter and a 3-tuple vector of XYZ. Scaling is applied to the numbers used in the testing, so max_l and dev_tol should be based on scaled values. The result will be a list of points for the parameter ranging between tmin and tmax.

    Note that scaling is only carried out when measuring distances and deviations. Other than
    that the values are all unscaled

    NB `f` may be something like nmm_func which returns (mu, (N, My, Mz)) when given mu
    """

    # print("\n=== Start of XYZgen ===")
    def dist3D(p1, p2):
        return ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2 + (p2[2] - p1[2]) ** 2) ** 0.5

    def mid_pt(p1, p2, h=0.5):
        m = h * p1[0] + (1 - h) * p2[0]
        return f(m)  # (m,f(m))

    up = [f(tmax)]  # [(tmax,f(tmax))]
    down = [f(tmin)]  # [(tmin,f(tmin))]

    # print('scale:', scale)
    # print('up:', up)
    # print('down:', down)

    h = 0.5
    i = 0
    m_pt_old = 0.0
    m_pt_diff = 0.5
    while len(up) > 0 and i < 500 and m_pt_diff > 0.00001 * dev_tol:
        m_pt = mid_pt(down[-1], up[-1], h)
        # print('up:', up)
        # print('m_pt:', m_pt)
        # print('down:', down)
        UD_dist = dist3D(vec3d.mul(down[-1][1], scale), vec3d.mul(up[-1][1], scale))
        # UM_dist = dist3D(vec3d.mul(m_pt[1], scale), vec3d.mul(up[-1][1], scale)) # not needed
        mid_pt_dev = abs(
            vec3d.dev(
                vec3d.mul(vec3d.sub(m_pt[1], down[-1][1]), scale),
                vec3d.mul(vec3d.sub(up[-1][1], down[-1][1]), scale),
            )
        )
        # print('h: {0:6.4g} | len(up): {1:4d} | len(dn): {2:4d} | UD: {3:6.2g} | UM: {4:6.2g} | m-pt_dev {5:6.4g} | m_pt {6:16.8g}'.format(h, len(up), len(down), UD_dist, UM_dist, mid_pt_dev, m_pt[0]))
        # print('h: {0:8.2g} | len(up): {1:6d} | m_pt {2} | up-dn dist: {3:6.2g} | mid-pt_devn {4:6.2g}'.format(h, len(up), m_pt, UD_dist, mid_pt_dev))
        #
        # if up pt is too far from down pt or deviation of the mid-pt from the up-down line is
        # too large then add mid-pt to up-stack
        if UD_dist > max_l or mid_pt_dev > dev_tol:
            up.append(m_pt)
        else:
            # look at adding bottom up point to down stack
            if UD_dist > dev_tol:  # or UM_dist < dev_tol:
                # if next point is close enough move up point to down stack
                down.append(up.pop())
                h = 0.5
            elif m_pt[0] / tmax > 0.999999:
                # mid-pt is too close to up pt
                up = []
                h = 0.5
            else:
                # if up pt is too close to down pt, discard and shift mid-pt
                up.pop()
                h *= 0.5
                # print('h, len(up)', h, len(up))
        i += 1  # counter to avoid infinite loops
        m_pt_diff = abs(m_pt[0] - m_pt_old)
        m_pt_old = m_pt[0]

    # if len(up) > 0:
    #    print("\n=== Exceeded limits (len(up) = {0}, m_pt_diff = {1:8.4g}) ===\n".format(len(up), m_pt_diff))

    # ==== temp addition ====
    # mu_rng = [(float(i) / 20.0)**0.5 for i in range(21)]
    # down.append(f(0.0))
    # for m in mu_rng:
    #    down.append(f(m))
    # =======================

    return down


def simplifyXY(coords, tol=0.001):
    """*** In process (copied from Functions.py) ****
    *** Needs to be converted into a simplifyXYZ function ****
    Returns a "simplified" polyline - it removes intermediate points if they are too close
    to the first point or if they are less than a certain distance (tolerance) from the line between
    the first and last points.
    Refer to the inline comments for detailed information on the function.
    Note that it requires the polyline to have at least three points!"""

    # Check length of vectors and ignore any components longer than 2 for calculating
    # the bounding box
    if len(coords[0]) == 2:
        bbox = vec2d.bbox(coords)
    else:
        bbox = vec2d.bbox([c[:2] for c in coords])

    out = []
    # print(bbox)
    Nfac = (bbox[1][0] - bbox[0][0]) ** -1.0
    Mfac = 0.5 * (bbox[1][1] - bbox[0][1]) ** -1.0
    Nfac0 = Nfac**-1
    Mfac0 = Mfac**-1

    ## Set up scaling functions
    def scale(x):  # scale
        if len(x) > 2:
            return vec2d.mul(x[:2], (Nfac, Mfac)) + x[2:]
        else:
            return vec2d.mul(x, (Nfac, Mfac))

    def rescale(x):  # rescale
        if len(x) > 2:
            return vec2d.mul(x[:2], (Nfac0, Mfac0)) + x[2:]
        else:
            return vec2d.mul(x, (Nfac0, Mfac0))

    ## Start of the simplification algorithm
    p1 = scale(coords[0])
    p2list = [scale(coords[1])]
    for pt in coords[2:]:
        p3 = scale(pt)
        # This needs to contain a checker based on deviation so that we don't throw
        # away accuracy that is needed. It will first need to check that the new point is
        # not essentially coincident, in which case it should be tossed...
        if vec2d.dist(p1[:2], p2list[-1][:2]) < 0.02 * tol:
            # throw away p2
            # p1 = p2list[-1] # don't change p1
            p2list = [p3]
        elif (
            max(abs(vec2d.dev(vec2d.sub(p1[:2], x[:2]), vec2d.sub(p1[:2], p3[:2]))) for x in p2list)
            < tol
        ):
            # the condition checks whether any deviation of the points in p2 is less
            # than the tolerance. If so, no deviation exceeds the tolerance, so we can
            # add p3 to the p2list
            p2list.append(p3)
        else:
            # in this case the deviation of the points in p2 is greater than the
            # tolerance. If so, we need to keep that last p2 point and we can put p1
            # in the sequence and we can rearrange the other points.
            out.append(rescale(p1))  # point added to list
            p1 = p2list[-1]
            p2list = [p3]
    # To end, we need to add the last three points to the list (after rescaling)
    if vec2d.dist(p1[:2], p2list[-1][:2]) > 0.02 * tol:
        out.append(rescale(p1))
    if (vec2d.dist(p2list[-1][:2], p3[:2]) > 0.02 * tol) and (
        abs(vec2d.dev(vec2d.sub(p1[:2], p2list[-1][:2]), vec2d.sub(p1[:2], p3[:2])))
    ) > tol:
        out.append(rescale(p2list[-1]))
    out.append(rescale(p3))
    return out


def simplifyXYZ(coords, tol=0.001):
    """*** In process (copied from Functions.py) ****
    Returns a "simplified" polyline - it removes intermediate points if they are too close
    to the first point or if they are less than a certain distance (tolerance) from the
    line between the first and last points.
    Refer to the inline comments for detailed information on the function.
    Note:
    1. that it requires the polyline to have at least three points!
    2. that additional 'coordinates' may be added to the end of each vector (e.g. (x, y, z, mu) )
       that can be used to carry additional information for each point (e.g. 'mu' value)"""

    # Check length of vectors and ignore any components longer than 3 for calculating
    # the bounding box
    if len(coords[0]) == 3:
        bbox = vec3d.bbox(coords)
    else:
        bbox = vec3d.bbox([c[:3] for c in coords])

    out = []
    # print(bbox)
    dims = vec3d.bbox_dims(bbox)
    Nfac0 = dims[0]
    M2fac0 = 2.0 * dims[1]
    M3fac0 = 2.0 * dims[2]
    Mfac0 = (M2fac0**2.0 + M3fac0**2.0) ** 0.5
    Nfac = Nfac0**-1.0
    Mfac = Mfac0**-1.0

    ## Set up scaling functions
    def scale(x):  # scale
        if len(x) > 3:
            return vec3d.mul(x[:3], (Nfac, Mfac, Mfac)) + x[3:]
        else:
            return vec3d.mul(x, (Nfac, Mfac, Mfac))

    def rescale(x):  # rescale
        if len(x) > 3:
            return vec3d.mul(x[:3], (Nfac0, Mfac0, Mfac0)) + x[3:]
        else:
            return vec3d.mul(x, (Nfac0, Mfac0, Mfac0))

    ## Start of the simplification algorithm
    p1 = scale(coords[0])
    p2list = [scale(coords[1])]
    for pt in coords[2:]:
        p3 = scale(pt)
        # This needs to contain a checker based on deviation so that we don't throw
        # away accuracy that is needed. It will first need to check that the new point is
        # not essentially coincident, in which case it should be tossed...
        if vec3d.dist(p1[:3], p2list[-1][:3]) < 0.02 * tol:
            # throw away p2
            # p1 = p2list[-1] # don't change p1
            p2list = [p3]
        elif (
            max(abs(vec3d.dev(vec3d.sub(p1[:3], x[:3]), vec3d.sub(p1[:3], p3[:3]))) for x in p2list)
            < tol
        ):
            # the condition checks whether any deviation of the points in p2 is less
            # than the tolerance. If so, no deviation exceeds the tolerance, so we can
            # add p3 to the p2list
            p2list.append(p3)
        else:
            # in this case the deviation of the points in p2 is greater than the
            # tolerance. If so, we need to keep that last p2 point and we can put p1
            # in the sequence and we can rearrange the other points.
            out.append(rescale(p1))  # point added to list
            p1 = p2list[-1]
            p2list = [p3]
    # To end, we need to add the last three points to the list (after rescaling)
    if vec3d.dist(p1, p2list[-1]) > 0.02 * tol:
        out.append(rescale(p1))
    if (vec3d.dist(p2list[-1], p3) > 0.02 * tol) and (
        abs(vec3d.dev(vec3d.sub(p1, p2list[-1]), vec3d.sub(p1, p3)))
    ) > tol:
        out.append(rescale(p2list[-1]))
    out.append(rescale(p3))
    return out


#
def tri_stitch(m, n, i=2, start=None, end=None, nd=None):
    """Returns triangles that stitch two lists of points (m & n) together.
    NB Points should have ascending coordinates in the i-direction
    (by default the z-dir)
    start and end points can be defined so that initial and/or final
    triangles can be defined
    """
    p = len(m[0]) if nd == None else min(nd, len(m[0]))
    # print('vector length is {}'.format(p))
    mi = iter(m)
    ni = iter(n)
    n1 = next(ni)  # ; print("n1", n1)
    m1 = next(mi)  # ; print("m1", m1)
    if start is not None:
        orig = start
    elif m1 is None or m1[i] > n1[i]:
        orig = n1
        n1 = next(ni, None)
    else:
        orig = m1
        m1 = next(ni, None)
    m2 = next(mi, None)
    n2 = next(ni, None)
    triangles = []
    # print(orig, m1, n1, m2, n2)
    while True:
        if m2 == None and n2 == None:
            # print("breaking")
            triangles.append((orig[:p], n1[:p], m1[:p]))
            break
        elif m2 == None:
            triangles.append((orig[:p], n1[:p], m1[:p]))
            orig = n1
            n1 = n2
            n2 = next(ni, None)  # ; print("n2", n2)
        elif n2 == None:
            triangles.append((orig[:p], n1[:p], m1[:p]))
            orig = m1
            m1 = m2
            m2 = next(mi, None)  # ; print("m2", m2)
        elif m2[i] > n2[i]:
            triangles.append((orig[:p], n1[:p], m1[:p]))
            orig = n1
            n1 = n2
            n2 = next(ni, None)  # ; print("n2", n2)
        else:
            triangles.append((orig[:p], n1[:p], m1[:p]))
            orig = m1
            m1 = m2
            m2 = next(mi, None)  # ; print("m2", m2)
    if end is not None:
        triangles.append((end[:p], m[-1][:p], n[-1][:p]))
    return triangles


# """
def bound_val_3D(coords: list[list[float]]) -> list[list[float]]:
    """Runs through x,y,z tuple triplets and extracts the values corresponding to
    (xmin,y,z), (xmax,y,z), (x,ymin,z), (x,ymax,z), (x,y,zmin), (x,y,zmax)"""
    xyz = coords[0]
    result = [xyz, xyz, xyz, xyz, xyz, xyz]
    for xyz in coords[1:]:
        x, y, z = xyz
        if x < result[0][0]:
            result[0] = xyz
        if x > result[1][0]:
            result[1] = xyz
        if y < result[2][1]:
            result[2] = xyz
        if y > result[3][1]:
            result[3] = xyz
        if z < result[4][2]:
            result[4] = xyz
        if z > result[5][2]:
            result[5] = xyz
    return result


# """


def area_2D_from_3D_list(num_list):
    """Returns 2D area when given a list of x,y,z,x,y,z... numbers (it drops the z-coord and closes the perimeter)"""
    if len(num_list) % 3 != 0:
        raise ValueError("List does not contain multiples of three values")
    if num_list[:3] != num_list[-3:]:
        num_list += num_list[:3]  # add first to end to close the perimeter

    x1, y1, _, *num_list = num_list
    area = 0
    while num_list:
        x2, y2, _, *num_list = num_list
        area += (x1 * y2 - x2 * y1) / 2.0
        x1, y1 = x2, y2
    return area


def main():
    # Sample sections defined by closed polylines
    R = [(-1.2, 0.7), (2.3, 0.7), (2.3, -0.9), (-1.2, -0.9), (-1.2, 0.7)]
    L = [(-1.2, 0.7), (2.3, 0.7), (2.3, -0.4), (0.9, -0.4), (0.9, -1.8), (-1.2, -1.8), (-1.2, 0.7)]
    T = [
        (-1.8, 0.6),
        (2.2, 0.6),
        (2.2, -0.2),
        (0.6, -0.2),
        (0.6, -1.7),
        (-1.1, -1.7),
        (-1.1, -0.4),
        (-1.8, -0.4),
        (-1.8, 0.6),
    ]
    C = [
        (-1.5, 0.8),
        (1.5, 0.8),
        (1.5, -0.6),
        (0.5, -0.6),
        (0.5, 0.3),
        (-0.5, 0.3),
        (-0.5, -0.6),
        (-1.5, -0.6),
        (-1.5, 0.8),
    ]
    W = [
        (-1.5, 0.8),
        (-0.9, 0.8),
        (-0.6, 0.3),
        (-0.3, 0.6),
        (0.3, 0.6),
        (0.6, 0.3),
        (0.9, 0.8),
        (1.5, 0.8),
        (1.2, -0.6),
        (0.5, -0.6),
        (0.0, 0.1),
        (-0.5, -0.6),
        (-1.2, -0.6),
        (-1.5, 0.8),
    ]
    D = [(-0.8, 1.3), (0.6, 1.3), (0.8, 0.9), (0.8, -1.3), (-0.8, -1.3), (-0.8, 1.3)]
    D2 = [(-1.4, 1.3), (0.2, 1.3), (0.8, 0.9), (0.8, -1.3), (-0.8, -1.3), (-1.4, 1.3)]

    sec1 = [(1.0, 2.3), (2.5, 1.4), (2.5, -1.4), (-2.5, -1.4), (-2.5, 1.4), (1.0, 2.3)]
    # print(sec1)
    sec2 = list(sec1)  # a copy
    # print(sec1.pop())
    all_sections = [R, L, T, C, W, D, D2]
    pass


if __name__ == "__main__":
    # execute only if run as a script
    main()
