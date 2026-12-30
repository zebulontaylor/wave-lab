"""Two additional regions for the fixed automatic workflow."""

if __package__:
    from .cases import Region
else:
    from cases import Region


def unseen():
    yield Region("delta5x3", dict(x=5, y=3), dict(delta=6),
                 ("{1'b0, x_q} - {3'b000, y_q}",), lambda x, y: ((x-y) & 63,))
    yield Region("swap3", dict(left=3, right=3, swap=1), dict(first=3, second=3),
                 ("swap_q ? right_q : left_q", "swap_q ? left_q : right_q"),
                 lambda a, b, sel: (b, a) if sel else (a, b))
