from math import atan2, cos, pi, sin  # , tan, log, log10, exp

# try:
#     from numba import jit, njit, vectorize, int32, float64, float32, jit_blah # deliberate error
# except ImportError:
#     def jit(*args, **kwargs):
#         def wrapper(func):
#             return func
#         return wrapper
#     def vectorize(*args, **kwargs):
#         def wrapper(func):
#             return func
#         return wrapper


# @jit
# def dist(v1,v2):
#     """calculates the magnitude of a 3D vector from point p1 to point p2"""
#     return ((v2[0]-v1[0])**2.0 + (v2[1]-v1[1])**2.0 + (v2[2]-v1[2])**2.0)**0.5


def mag(self):
    """calculates the magnitude of a 3D vector"""
    return (self[0] ** 2.0 + self[1] ** 2.0 + self[2] ** 2.0) ** 0.5


# @jit
def neg(self):
    """calculates the negative of a 3D vector"""
    return (-self[0], -self[1], -self[2])


def cosine_vectors(self):
    return (self[0] / mag(self), self[1] / mag(self), self[2] / mag(self))


def dist(p1, p2):
    """Returns the distance between two 3D points"""
    return ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2 + (p2[2] - p1[2]) ** 2) ** 0.5


def dot(self, other):
    return self[0] * other[0] + self[1] * other[1] + self[2] * other[2]


def cross(self, other):
    return (
        self[1] * other[2] - self[2] * other[1],
        self[2] * other[0] - self[0] * other[2],
        self[0] * other[1] - self[1] * other[0],
    )


def __add__(self, other):
    return (self[0] + other[0], self[1] + other[1], self[2] + other[2])


def add(self, other):
    return (self[0] + other[0], self[1] + other[1], self[2] + other[2])


def __sub__(self, other):
    return (self[0] - other[0], self[1] - other[1], self[2] - other[2])


def sub(self, other):
    return (self[0] - other[0], self[1] - other[1], self[2] - other[2])


def __mul__(self, other):
    return (self[0] * other[0], self[1] * other[1], self[2] * other[2])


def mul(self, other):
    return (self[0] * other[0], self[1] * other[1], self[2] * other[2])


def __div__(self, other):
    return (self[0] / other[0], self[1] / other[1], self[2] / other[2])


def div(self, other):
    return (self[0] / other[0], self[1] / other[1], self[2] / other[2])
    # if __eq__ is defined then __hash__ should also be defined
    # def __eq__(self, other):
    #    return (self[0] == other[0] and self[1] == other[1] and self[2] == other[2])


def cos_sim(self, other, default=None):
    """Returns cosine similarity for one vector (self) with another (other)
    NB By default it returns 'None', but it may be appropriate to return another"""
    ms = mag(self)
    mo = mag(other)
    return dot(self, other) / ms / mo if not (ms == 0.0 or mo == 0.0) else default


def rotR(self, ang, other):
    """Returns the vector 'self' rotated by an angle of 'ang' radians about the axis
    vector 'other'  (ax, default 0,0,1) by means of Rodrigues' formula"""
    return (
        scale(self, cos(ang))
        + scale(cross(other, self), sin(ang))
        + scale(other, (1.0 - cos(ang)) * (dot(self, other)))
    )


def rotQ(self, ang, other):
    """Returns the vector (self) rotated by an angle of 'ang' radians about the axis
    vector (other) by means of quaternions
    This function does not require the generation of quaternions, but relies on
    their properties."""
    q_w = cos(0.5 * ang)
    q_xyz = scale(other, sin(0.5 * ang))
    t = cross(q_xyz, self)
    return self + scale(t, 2.0 * q_w) + cross(q_xyz, scale(t, 2.0))


def rotQdeg(self, deg, other):
    """Returns the vector (self) rotated by an angle of 'deg' degrees about the axis
    vector (other) by means of quaternions
    This function does not require the generation of quaternions, but relies on
    their properties."""
    ang = pi * deg / 180
    return rotQ(self, ang, other)


def rot_x(self, ang):
    """Returns the vector rotated by an angle of 'ang' radians about the X-axis"""
    y = cos(ang) * self[1] - sin(ang) * self[2]
    z = sin(ang) * self[1] + cos(ang) * self[2]
    return (self[0], y, z)


def rot_y(self, ang):
    """Returns the vector rotated by an angle of 'ang' radians about the Y-axis"""
    z = cos(ang) * self[2] - sin(ang) * self[0]
    x = sin(ang) * self[2] + cos(ang) * self[0]
    return (x, self[1], z)


def rot_z(self, ang):
    """Returns the vector rotated by an angle of 'ang' radians about the Z-axis"""
    x = cos(ang) * self[0] - sin(ang) * self[1]
    y = sin(ang) * self[0] + cos(ang) * self[1]
    return (x, y, self[2])


def cart2cyl(self):
    """Returns an (r, theta, z) tuple if passed an (x, y, z) tuple"""
    return ((self[0] ** 2.0 + self[1] ** 2.0) ** 0.5, atan2(self[1], self[0]), self[2])


def cyl2cart(self):
    """Returns an (x, y, z) tuple if passed an (r, theta, z) tuple"""
    return (self[0] * cos(self[1]), self[0] * sin(self[1]), self[2])


def remap(self, order):
    """Returns a remapped vector based on the specified order
    (in the form of an integer tuple)
    i.e remap((0.0, 1.1, -2.2), (1, 2, 0)) returns (1.1, -2.2, 0.0)"""
    return (self[order[0]], self[order[1]], self[order[2]])


def func(self, f, other):
    return (f(self[0], other[0]), f(self[1], other[1]), f(self[2], other[2]))


def scale(self, scale):
    """Returns a scaled vector"""
    return (self[0] * scale, self[1] * scale, self[2] * scale)


def unit(self, magn=1.0):
    """Returns a unit vector or vector with a specified magnitude (magn)"""
    fac = magn / mag(self)
    return (self[0] * fac, self[1] * fac, self[2] * fac)


# @jit
def dev(v1, v2):
    """Provides the perpendicular distance (deviation) of the end of line v1 from line v2"""
    v2mag = mag(v2)
    return 0 if v2mag == 0 else mag(cross(v1, v2)) / v2mag


# def bbox(self, magn = 1.0):
#    """Returns bounding box coordinates"""
#    pass
#    return


def bbox(coords):
    """Runs through x,y,z tuple triplets and extracts the values corresponding to
    (xmin,ymin,zmin),(xmax,ymax,zmin)"""
    xmin, xmax = coords[0][0], coords[0][0]
    ymin, ymax = coords[0][1], coords[0][1]
    zmin, zmax = coords[0][2], coords[0][2]
    for xyz in coords[1:]:
        x, y, z = xyz
        if x < xmin:
            xmin = x
        if x > xmax:
            xmax = x
        if y < ymin:
            ymin = y
        if y > ymax:
            ymax = y
        if z < zmin:
            zmin = z
        if z > zmax:
            zmax = z
    return [(xmin, ymin, zmin), (xmax, ymax, zmax)]


def bbox2(coords):
    """Runs through x,y,z tuple triplets and extracts the values corresponding to
    (xmin,ymin,zmin),(xmax,ymax,zmin),(xmax - xmin, ymax - ymin, zmax - zmin)"""
    xmin, xmax = coords[0][0], coords[0][0]
    ymin, ymax = coords[0][1], coords[0][1]
    zmin, zmax = coords[0][2], coords[0][2]
    for xyz in coords[1:]:
        x, y, z = xyz
        if x < xmin:
            xmin = x
        if x > xmax:
            xmax = x
        if y < ymin:
            ymin = y
        if y > ymax:
            ymax = y
        if z < zmin:
            zmin = z
        if z > zmax:
            zmax = z
    return (xmin, ymin, zmin), (xmax, ymax, zmax), (xmax - xmin, ymax - ymin, zmax - zmin)


def bbox_dims(bbox):
    """Returns the 3D dimensions of the 3D bounding box
    input:
        bbox - 3D bounding box defined as tuple of tuples ((xmin,ymin,zmin),(xmax,ymax,zmax))
    output:
        bbox - 3D dimensions defined as a tuple(x_dim, y_dim, z_dim)
    """
    return sub(bbox[1], bbox[0])


def extend_bbox(bbox, tol=0.000001, b_end_1=True, b_end_2=True):
    """Returns 3D bounding box coordinates extended by some ratio ('tol') of the
    3D dimensions of the box.
    input:
        bbox - 3D bounding box defined as tuple of tuples ((xmin,ymin,zmin),(xmax,ymax,zmax))
        tol - the ratio of the dimension by which bbox is to be extended (default 0.000001)
        b_end_1 - (True / False) whether to extend end 1 (default True)
        b_end_2 - (True / False) whether to extend end 2 (default True)
    output:
        extended 3D bounding box - defined as tuple of tuples
    """
    end_1, end_2 = bbox
    delta_dim = scale(sub(end_2, end_1), tol)
    return (sub(end_1, delta_dim) if b_end_1 else end_1), (
        add(end_2, delta_dim) if b_end_1 else end_1
    )


def extend_bbox2(bbox_2, tol=0.000001, b_end_1=True, b_end_2=True):
    end_1, end_2, dims = bbox_2
    delta_dim = scale(dims, tol)
    return (sub(end_1, delta_dim) if b_end_1 else end_1), (
        add(end_2, delta_dim) if b_end_1 else end_1
    )


def sides2area(l1, l2, l3):
    """Heron's formula - area of triangle calculated from lengths of 3 sides"""
    s = 0.5 * (l1 + l2 + l3)
    return (s * (s - l1) * (s - l2) * (s - l3)) ** 0.5


def coeff_3pt_plane(pt1, pt2, pt3):
    """Returns coefficients for plane from three points
    output: (A, B, C, D) for Ax + By + Cz = D"""
    norm = cross(sub(pt2, pt1), sub(pt3, pt1))
    const = dot(norm, pt1)
    return (norm[0], norm[1], norm[2], const)


def interp_z(pt0, pt1, pt2, pt3):
    """For three points pt1, pt2, pt3; returns new pt0
    with new z coordinate calculated such that it lies on the
    plane of those three points
    z = (D - Ax - By) / C"""
    A, B, C, D = coeff_3pt_plane(pt1, pt2, pt3)
    return (pt0[0], pt0[1], (D - A * pt0[0] - B * pt0[1]) / C)


def interp_z2(pt0, tri, ax=2):
    """For three points pt1, pt2, pt3; returns new pt0
    with new z coordinate calculated such that it lies on the
    plane of those three points
    z = (D - Ax - By) / C"""
    i = (ax + 1) % 3
    j = (ax + 2) % 3
    # k = ax

    pt1, pt2, pt3 = tri
    A, B, C, D = coeff_3pt_plane(pt1, pt2, pt3)
    return (D - A * pt0[i] - B * pt0[j]) / C


def length_interp_z(z1, z2, z3, l1, l2, l3, l01, l02, l03, n=1.0):
    """Returns the interpolated z-value for a point relative to z-values
    defined at three points. For n=1, this is equal to a linear interpolation
    - i.e. the assumption that the z-values lie on a plane

    The weighting is defined based on the distances between the point
    of interest (p0) and the points p1, p2 & p3 with z-values z1, z2, & z3):
        l1, l2 & l3 are the lengths of the opposite sides to points p1, p2 & p3
        l01, l02 & l03 are the lengths from the point of interest (p0) to points p1, p2 & p3
        a0 is the area subtended by sides of the triangle p1, p2, p3
        a1 is the area subtended by sides of the sub-triangle p0, p2, p3
        a2 is the area subtended by sides of the sub-triangle p1, p0, p3
        a3 is the area subtended by sides of the sub-triangle p1, p2, p0

    The following conclusions may be drawn:
    - p0 is inside the triangle if a0 = a1 + a2 + a3
    - p0 is outside of line 3 (opposite p3) if a0 = a1 + a2 - a3
    - p0 is outside of lines 2 & 3 (near p1) if a0 = a1 - a2 - a3
    """
    # a0 = sides2area(l1, l2, l3)
    a1 = sides2area(l1, l02, l03)
    a2 = sides2area(l2, l03, l01)
    a3 = sides2area(l3, l01, l02)
    sum_a = a1**n + a2**n + a3**n
    # the result (for n = 1) is the same as a linear interpolation
    return (a1**n * z1 + a2**n * z2 + a3**n * z3) / sum_a


def main():
    rotR((1.0, 1.0, 0.0), pi, (0.0, 0.0, 1.0))
    rotQ((1.0, 1.0, 0.0), pi, (0.0, 0.0, 1.0))
    rot_z((1.0, 1.0, 0.0), pi)

    pass


if __name__ == "__main__":
    # execute only if run as a script
    main()
