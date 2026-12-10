"""Exact v0.7 model checks. All decision examples are constructed, not NYC estimates."""
from fractions import Fraction as Q


def box(lower, upper):
    if lower > upper:
        raise ValueError('reversed interval')
    return lower, upper


def loss_counts(eligible, known_loss, unresolved):
    """Deterministic missing-label bounds, conditional on known eligible denominator."""
    if eligible is None:
        return None
    if eligible <= 0 or min(known_loss, unresolved) < 0 or known_loss + unresolved > eligible:
        raise ValueError('invalid eligibility/labels')
    return Q(known_loss, eligible), Q(known_loss + unresolved, eligible)


def difference(z, h):
    if z is None or h is None:
        return None
    box(*z)
    box(*h)
    return z[0] - h[1], z[1] - h[0]


def gate(bounds, ceiling=0):
    if bounds is None:
        return 'UNKNOWN'
    low, high = box(*bounds)
    return 'PASS' if high <= ceiling else 'FAIL' if low > ceiling else 'UNKNOWN'


def expand(rows, cap=None):
    """Joint robust volume interval for one affine capacity segment from A.

    A row is (fixed upper bound, slope upper bound). Rows span all metrics and
    all explicitly required joint conditions. A missing row/cap cannot pass.
    Integer x counts enabled eligible task slots; zero activation is separate.
    """
    if cap is None:
        raise ValueError('cap must carry a value or explicit unknown')
    if cap[0] == 'known':
        hi = cap[1]
        if type(hi) is not int or hi < 0:
            raise ValueError('capacity must be a nonnegative integer')
    elif cap == ('unknown', None):
        hi = None
    else:
        raise ValueError('invalid cap status')
    rows = tuple(rows or ())
    if not rows:
        return 'UNKNOWN', None
    lo = 1
    unknown = hi is None
    for row in rows:
        if row is None:
            unknown = True
            continue
        fixed, slope = map(Q, row)
        if slope < 0:
            threshold = fixed / -slope
            lo = max(lo, -(-threshold.numerator // threshold.denominator))
        elif slope > 0:
            threshold = -fixed / slope
            bound = threshold.numerator // threshold.denominator
            hi = bound if hi is None else min(hi, bound)
        elif fixed > 0:
            return 'NO_CERTIFIED_VOLUME', None
    if hi is not None and hi < lo:
        return 'NO_CERTIFIED_VOLUME', None
    if unknown:
        return 'UNKNOWN', None
    return 'PASS', (lo, hi)


def main():
    # Illustrate how observed-case comparisons can mask uncertainty.
    h, s = loss_counts(100, 4, 2), loss_counts(100, 2, 8)
    assert h == (Q(4, 100), Q(6, 100)) and s == (Q(2, 100), Q(10, 100))
    assert Q(2, 92) < Q(4, 98)  # Complete-case loss rates, not eligible-population rates.
    d = difference(s, h)
    assert d == (Q(-4, 100), Q(6, 100)) and gate(d) == 'UNKNOWN'
    assert d == (min(Q(x - y, 100) for x in range(2, 11) for y in range(4, 7)),
                 max(Q(x - y, 100) for x in range(2, 11) for y in range(4, 7)))
    assert gate(difference(loss_counts(None, 0, 0), h)) == 'UNKNOWN'
    # If follow-up resolves 7 of S's 8 previously unresolved as non-losses,
    # at most 3 of 100 will be losses in S vs at least 4 in H.
    assert gate(difference(loss_counts(100, 2, 1), h)) == 'PASS'
    assert gate(difference(loss_counts(100, 7, 0), h)) == 'FAIL'
    assert gate((0, 0)) == 'PASS' and gate(None) == 'UNKNOWN'
    for impossible in ((0, 0, 0), (10, 5, 6), (10, -1, 0)):
        try:
            loss_counts(*impossible)
        except ValueError:
            pass
        else:
            raise AssertionError(impossible)
    # Marginal totals can be identical with very different reporting rates.
    # Optimistic synthetic case: same known household frame, at most one report per unit.
    affected = set(range(20))
    reported_low = {0, 1, *range(20, 28)}
    reported_high = set(range(10))
    assert len(reported_low) == len(reported_high) == 10
    assert reported_low | reported_high | affected <= set(range(100))
    assert (Q(len(affected & reported_low), len(affected)),
            Q(len(affected & reported_high), len(affected))) == (Q(1, 10), Q(1, 2))
    # Upper difference coefficients for E, C, total W and peak site's water.
    # Separate physical units per row; the rows are never summed.
    rows = [('0.12', '-0.003'), ('0.05', '-0.002'), ('-0.60', '0.01'), ('-0.55', '0.01')]
    assert expand(rows, ('known', 80)) == ('PASS', (40, 55))
    assert expand(iter(rows), ('known', 80)) == ('PASS', (40, 55))
    assert expand(iter(()), ('known', 80)) == ('UNKNOWN', None)
    assert expand(rows, ('known', 45)) == ('PASS', (40, 45))
    assert expand(rows, ('known', 39)) == ('NO_CERTIFIED_VOLUME', None)
    assert expand(rows, ('known', 0)) == ('NO_CERTIFIED_VOLUME', None)
    assert expand(rows + [None], ('known', 80)) == ('UNKNOWN', None)
    assert expand(rows, ('unknown', None)) == ('UNKNOWN', None)
    assert expand(rows + [(1, 0)], ('known', 80)) == ('NO_CERTIFIED_VOLUME', None)
    assert expand([('0.12', '-0.0029'), ('-0.55', '0.01')], ('known', 80)) == ('PASS', (42, 55))
    assert expand([('1.001', '0.001')], ('known', 80)) == ('NO_CERTIFIED_VOLUME', None)
    brute = [x for x in range(1, 81) if all(Q(f) + x * Q(d) <= 0 for f, d in rows)]
    assert brute == list(range(40, 56))
    print('Constructed checks: missing labels [-4,+6] pp; volume [40,55]; cap 39 empty.')
    print('PASS: eligibility, extreme labels, follow-up, equal margins with different overlaps, equality, missing evidence, integer bounds, exhaustive scan.')


if __name__ == '__main__':
    main()
