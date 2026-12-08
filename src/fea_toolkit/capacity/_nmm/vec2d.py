from math import cos, pi, sin


def mag(self):
    """calculates the magnitude of a 2D vector"""
    return (self[0] ** 2.0 + self[1] ** 2.0) ** 0.5


def neg(self):
    """calculates the negative of a 2D vector"""
    return (-self[0], -self[1])


def dist(p1, p2):
    """Returns the distance between two 2D points"""
    return ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2) ** 0.5


def cosine_vectors(self):
    """Returns the cosine vectors"""
    return (self[0] / mag(self), self[1] / mag(self))


def dot(self, other):
    return self[0] * other[0] + self[1] * other[1]


def cross(self, other):
    """Returns the 2D cross product of the two vectors"""
    return self[0] * other[1] - self[1] * other[0]


## def dev(v1,v2):  # defined lower down
##    """Provides the perpendicular distance of the end of line v1 from line v2"""
##    mag0 = (v2[0]**2.0 + v2[1]**2.0)**0.5
##    return 0 if mag0 == 0 else cross(v1,v2) / mag0


#
def add(self, other):
    """Returns the 2D itemwise addition of the two vectors"""
    return (self[0] + other[0], self[1] + other[1])


def translate(self, other):
    """Returns a translated point"""
    return (self[0] + other[0], self[1] + other[1])


def sub(self, other):
    return (self[0] - other[0], self[1] - other[1])


def mul(self, other):
    """Returns the 2D dot product of the two vectors"""
    return (self[0] * other[0], self[1] * other[1])


def div(self, other):
    return (self[0] / other[0], self[1] / other[1])


def cos_sim(self, other, default=None):
    """Returns the cosine similarity - the angle calculated using the dot cosine relationship"""
    ms = mag(self)
    mo = mag(other)
    return dot(self, other) / ms / mo if not (ms == 0.0 or mo == 0.0) else default


def rot_z(self, ang):
    """Returns the vector rotated by an angle of 'ang' radians about the Z-axis"""
    x = cos(ang) * self[0] - sin(ang) * self[1]
    y = sin(ang) * self[0] + cos(ang) * self[1]
    return (x, y)


def rotate(self, ang):
    """Returns the vector rotated by an angle of 'ang' radians about the Z-axis"""
    x = cos(ang) * self[0] - sin(ang) * self[1]
    y = sin(ang) * self[0] + cos(ang) * self[1]
    return (x, y)


def rot_z_deg(self, deg):
    """Returns the vector rotated by an angle of 'deg' degrees about the Z-axis"""
    ang = deg * pi / 180.0
    x = cos(ang) * self[0] - sin(ang) * self[1]
    y = sin(ang) * self[0] + cos(ang) * self[1]
    return (x, y)


def scale(self, scale):
    """Returns the vector scaled by a factor 'scale'"""
    return (self[0] * scale, self[1] * scale)


def unit(self, magn=1.0):
    """Returns the unit vector (optionally scaled by a factor 'magn')"""
    fac = magn / mag(self)
    return (self[0] * fac, self[1] * fac)


def mid(p1, p2, h=0.5):
    """returns a point between the two points (h is position parameter defaulting to mid-point)"""
    return h * p1[0] + (1 - h) * p2[0]


def dev(v1, v2):
    """Provides the perpendicular distance of the end of line v1 from line v2"""
    v2mag = (v2[0] ** 2.0 + v2[1] ** 2.0) ** 0.5
    return 0 if v2mag == 0 else cross(v1, v2) / v2mag


def ave(v1, v2):
    """Returns the midpoint between to points (average)"""
    return 0.5 * (v1[0] + v2[0]), 0.5 * (v1[1] + v2[1])


def bbox(coords):
    """Runs through x,y tuple triplets and extracts the values corresponding to
    (xmin,ymin),(xmax,ymax)"""
    xmin, xmax = coords[0][0], coords[0][0]
    ymin, ymax = coords[0][1], coords[0][1]
    for xy in coords[1:]:
        x, y = xy
        if x < xmin:
            xmin = x
        if x > xmax:
            xmax = x
        if y < ymin:
            ymin = y
        if y > ymax:
            ymax = y
    return [(xmin, ymin), (xmax, ymax)]


def bbox2(coords):
    """Runs through x,y tuple triplets and extracts the values corresponding to
    (xmin,ymin),(xmax,ymax),(xmax - xmin, ymax - ymin)"""
    xmin, xmax = coords[0][0], coords[0][0]
    ymin, ymax = coords[0][1], coords[0][1]
    # zmin, zmax = coords[0][2], coords[0][2]
    for xy in coords[1:]:
        x, y = xy
        if x < xmin:
            xmin = x
        if x > xmax:
            xmax = x
        if y < ymin:
            ymin = y
        if y > ymax:
            ymax = y
    return (xmin, ymin), (xmax, ymax), (xmax - xmin, ymax - ymin)


def sides2area(l1, l2, l3):
    """Heron's formula - area of triangle calculated from lengths of 3 sides"""
    s = 0.5 * (l1 + l2 + l3)
    return (s * (s - l1) * (s - l2) * (s - l3)) ** 0.5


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
    # a0 = sides2area(l1, l2, l3) # not used
    a1 = sides2area(l1, l02, l03)
    a2 = sides2area(l2, l03, l01)
    a3 = sides2area(l3, l01, l02)
    sum_a = a1**n + a2**n + a3**n
    # the result (for n = 1) is the same as a linear interpolation
    return (a1**n * z1 + a2**n * z2 + a3**n * z3) / sum_a


def main():
    p1 = (0.1, 0.2)
    p2 = (-0.5, 0.8)
    print(p1, p2, dot(p1, p2), cross(p1, p2))


if __name__ == "__main__":
    # execute only if run as a script
    main()
