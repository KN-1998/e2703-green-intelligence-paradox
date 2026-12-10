"""E2705 model acceptance fixture. Exact Decimal arithmetic; no city forecasts.
See docs/建模完整版.md §§5–6 and research/联合压力参数.md for every input.
"""
from decimal import Decimal as D
from itertools import product
from unittest.mock import patch

from e2705_v05_checks import GAMMA, H, SITES, ledger

ZERO, ONE = D(0), D(1)
GROUPS = ("protected-channel", "other")
CLASSES = ("HPD", "DOT", "DEP")
# p by group; extra per captured event; false SR per latent event;
# staff slot/SR; audited success among processed unique events;
# inference executions/SR; task kWh/1000; fixed IT kWh; gross avoided gal;
# staff-independent incremental repeat visit gal/extra SR; avoided city water L;
# variable cost per SR and fixed cost in notional credits.
POLICIES = {
    "H": (".75", ".85", ".05", "0", "1", "1", "0", "0", "0", "0", "0", "0", ".02", "0"),
    "S": (".80", ".87", ".08", ".01", ".8", "1", "1", ".002", ".02", ".006", ".000002", ".20", ".015", "5"),
    "A": (".82", ".94", ".20", ".02", ".45", ".99", "3", ".047", ".30", ".070", ".000010", "6", ".010", "12"),
}
# Latent events per class before cohort split; site; PUE, WUE overrides;
# carbon; staff capacity multiplier; WUE consumption budget L (NOT withdrawal);
# variable IT efficiency multiplier; extra-registration multipliers keyed by policy; budget.
FUTURES = {
    "hot_water": ((1000, 1250, 1250), "Texas", "1.40", "1.00", ".40", ".70", ".035", "1", {"H": "1", "S": "1.5", "A": "2"}, "70"),
    "rapid_decarbon": ((1000, 1000, 1000), "Iowa", None, None, ".08", "1", ".15", "1", {"H": "1", "S": "1", "A": "1"}, "70"),
    "efficient_high_demand": ((1500, 1500, 1500), "Texas", None, None, ".40", "1", ".15", ".50", {"H": "1", "S": "1.5", "A": "5"}, "70"),
}


def evaluate(future, policy, *, city_water_credit=True, added_staff=None):
    n, site, pue1, w1, c, cap, water_cap, eff, extras, budget = FUTURES[future]
    p0, p1, extra, false, staff, quality, calls, kwh, fixed, gross, redo, water, cost, license_fee = map(D, POLICIES[policy])
    extra *= D(extras[policy])
    pue0, w0, ewif = SITES[site]
    pue = D(pue0 if pue1 is None else pue1)
    wue = D(w0 if w1 is None else w1)
    c, cap, water_cap, eff, budget, q = map(D, (c, cap, water_cap, eff, budget, ewif))
    if added_staff is not None and (policy != 'H' or set(added_staff) != set(product(CLASSES, GROUPS))
                                    or any(v < 0 for v in added_staff.values())):
        raise ValueError('added_staff must give nonnegative additions for every H stratum')
    rows = {}
    scale = D(sum(n)) / 3000
    sr_total = extra_total = ZERO
    for i, j in product(range(3), range(2)):
        share = D('.4') if j == 0 else D('.6')
        latent = D(n[i]) * share
        captured = latent * (p0, p1)[j]
        repeated = captured * extra
        sr = captured + repeated + latent * false
        staff_needed = sr * staff
        capacity = D(1000) * share * D('.95') * cap
        if added_staff is not None:
            capacity += added_staff[(CLASSES[i], GROUPS[j])]
        # Deliberate subgroup error shock in the high-demand stress case.
        quality_here = quality * (D(".85") if future == "efficient_high_demand" and policy == "A" and j == 0 else ONE)
        processed_share = ONE if staff_needed == ZERO else min(ONE, capacity / staff_needed)
        served = captured * processed_share * quality_here
        rows[(CLASSES[i], GROUPS[j])] = (latent, captured, sr, served, staff_needed, capacity)
        sr_total += sr
        extra_total += repeated
    # No credit for unserved necessary physical work: full demand-side envelope.
    avoided_gal = scale * gross - extra_total * redo
    it = fixed + sr_total * calls * kwh / 1000 * eff
    e, local, power_water, total = ledger(it, pue, wue, q)
    return dict(rows=rows, sr=sr_total, extra=extra_total, it=it, facility=e,
                local=local, power_water=power_water, avoided_gal=avoided_gal,
                delta=(e - H * avoided_gal, e * c - GAMMA * avoided_gal, total - (water * scale if city_water_credit else ZERO)),
                budget_cost=cost * sr_total + license_fee,
                water_cap=water_cap, budget=budget)


def compare(future, policy, *, city_water_credit=True):
    h = evaluate(future, "H")
    a = evaluate(future, policy, city_water_credit=city_water_credit)
    # Both adequacy and non-inferiority. H may itself fail adequacy under stress.
    # Threshold .70 is a synthetic diagnostic, not an official service standard.
    coverage = {k: r[3]/r[0] for k, r in a['rows'].items()}
    adequacy_margin = min(v-D('.70') for v in coverage.values())
    non_inferiority = min(v-h['rows'][k][3]/h['rows'][k][0] for k, v in coverage.items())
    reserve = min(r[5]-r[4] for r in a['rows'].values())
    e, c, w = a['delta']
    gates = {
        'coverage_floor': adequacy_margin >= 0,
        'coverage_noninferiority': non_inferiority >= 0,
        'staff_headroom': reserve >= 0,
        'site_consumption': a['local'] <= a['water_cap'],
        'budget': a['budget_cost'] <= a['budget'],
        'energy': e <= 0,
        'carbon': c <= 0,
        'water': w <= 0,
    }
    failed = [name for name, passed in gates.items() if not passed]
    return a, coverage, reserve, failed


def main():
    for f in FUTURES:
        for p in POLICIES:
            a, cov, reserve, fails = compare(f,p)
            assert all(ZERO <= v <= ONE for v in cov.values())
            assert a['sr'] == sum(r[2] for r in a['rows'].values())
            assert a['it'] >= 0 and a['facility'] >= a['it'] and a['local'] >= 0
            assert [r[0] for r in a['rows'].values()] == [r[0] for r in evaluate(f,'H')['rows'].values()]
            if p == 'H':
                assert a['delta'] == (ZERO, ZERO, ZERO)
            print(f"{f} {p} SR={a['sr']:.2f} IT={a['it']:.6f} gal={a['avoided_gal']:.6f} "
                  f"delta={'/'.join(f'{d:.6f}' for d in a['delta'])} "
                  f"site_L={a['local']:.6f} slots={reserve:.3f} cost={a['budget_cost']:.6f} "
                  f"cov_min={min(cov.values()):.4%} first={fails[0] if fails else '-'} "
                  f"failed={','.join(fails) or '-'}")
    s, _, _, failed = compare('rapid_decarbon', 'S')
    assert not failed and all(d < 0 for d in s['delta'])
    assert 'site_consumption' in compare('hot_water', 'A')[3]
    assert 'coverage_noninferiority' in compare('efficient_high_demand', 'A')[3]
    # Pure subgroup failure: hypothetical crowding/quality shock, not observed bias.
    _, cov, _, failures = compare('efficient_high_demand', 'A')
    _, manual_cov, _, _ = compare('efficient_high_demand', 'H')
    assert cov[('HPD', 'protected-channel')] < manual_cov[('HPD', 'protected-channel')]
    assert cov[('HPD', 'other')] > manual_cov[('HPD', 'other')]
    a_d = evaluate('rapid_decarbon', 'A')
    a_e = evaluate('efficient_high_demand', 'A')
    assert (a_e['it']-D('.30')) > (a_d['it']-D('.30'))
    _, _, _, h_f = compare('hot_water', 'H')
    assert 'coverage_floor' in h_f  # manual fallback is not by itself recovery
    assert a_d['local'] < a_d['water_cap']
    s_hot, _, _, _ = compare('hot_water', 'S')
    assert s_hot['rows'][('DOT', 'other')][4:] == (D('590.64'), D('399'))
    assert sum(max(ZERO, r[4] - r[5]) for r in s_hot['rows'].values()) == D('673.512')
    # Withdraw city water-savings assumption: both decarbonized options add water.
    assert s['local'] + s['power_water'] == D('0.0954467687424')
    assert a_d['local'] + a_d['power_water'] == D('2.847521801088')
    a_hot, _, _, hot_f = compare('hot_water', 'A')
    assert a_hot['delta'][2] < 0 < a_hot['local'] - a_hot['water_cap']
    assert 'water' not in hot_f and 'site_consumption' in hot_f

    n, site, pue, _, carbon, capacity, _, efficiency, extras, budget = FUTURES['rapid_decarbon']
    zero_wue = (n, site, pue, ZERO, carbon, capacity, ZERO, efficiency, extras, budget)
    with patch.dict(FUTURES, {'rapid_decarbon': zero_wue}):
        s_dry, _, _, failed = compare('rapid_decarbon', 'S')
        assert s_dry['local'] == ZERO and s_dry['power_water'] > ZERO
        assert 'site_consumption' not in failed

    with patch.dict(POLICIES, {'H': (ZERO, *POLICIES['H'][1:])}):
        no_capture, coverage, _, failed = compare('rapid_decarbon', 'H')
        group = ('HPD', 'protected-channel')
        assert no_capture['rows'][group][0] > ZERO and no_capture['rows'][group][4] == ZERO
        assert coverage[group] == ZERO and 'coverage_floor' in failed
    print('PASS: nine paired model cases; volume, service, H zero, and scenario checks')


if __name__ == '__main__':
    main()
