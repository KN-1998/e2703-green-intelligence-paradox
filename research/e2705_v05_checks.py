"""Reproduce v0.5 conditional physical ledger; no fitted/forecast municipal inputs."""
from decimal import Decimal as D

# V54 Li et al., arXiv:2304.03271v5, PDF p.5 Table 1
SITES = {
    "Arizona": ("1.18", "1.63", "4.959"),
    "Iowa": ("1.16", "0.14", "3.104"),
    "Texas": ("1.28", "0.25", "1.287"),
    "Virginia": ("1.14", "0.14", "2.385"),
    "Washington": ("1.15", "0.95", "9.501"),
}
# V51 DCAS FY2025 use-based fuel economy, PDF pp.9-10
MPG = {"light24": "15.47", "light25": "18.25", "medium24": "8.29", "medium25": "8.33"}
# V52 EIA sample Btu conversion factors, plus v0.3 EPA/eGRID/Luccioni anchors
H = D(120214) / D(3412)
GAMMA = D("8.887")
C_NYCW = D("0.392694873")
SR = sum((264750, 71158, 55539))
TASK_KWH = D(SR) * D("0.047") / 1000


def ledger(it, pue, onsite, ewif):
    facility = it * pue
    local_water = it * onsite
    power_water = facility * ewif
    return facility, local_water, power_water, local_water + power_water


def site(name, it=D(1000)):
    return ledger(it, *map(D, SITES[name]))


def thresholds(facility, carbon, other_e=D(0), other_c=D(0)):
    return (facility + other_e) / H, (facility * carbon + other_c) / GAMMA


def main():
    assert SR == 391447 and TASK_KWH == D("18.398009")
    g_e, g_c = thresholds(TASK_KWH, C_NYCW)
    print(f"matched SR={SR}; conditional generation-task kWh={TASK_KWH}")
    print(f"fuel heat kWh/gal={H:.6f}; G_E/lambda={g_e:.6f}; G_C/lambda={g_c:.6f}")
    print(f"carbon kg/lambda={TASK_KWH*C_NYCW:.6f}; switch kg/kWh={GAMMA/H:.6f}")
    for name, mpg in MPG.items():
        print(f"{name}: miles/lambda energy={g_e*D(mpg):.3f}; carbon={g_c*D(mpg):.3f}")
    for name in SITES:
        print(name, *(f"{x:.2f}" for x in site(name)))
    ia, tx = site("Iowa"), site("Texas")
    assert ia == tuple(map(D, ("1160", "140", "3600.64", "3740.64")))
    assert tx == tuple(map(D, ("1280", "250", "1647.36", "1897.36")))
    assert tx[0]-ia[0] == 120 and tx[1]-ia[1] == 110
    assert ia[-1]-tx[-1] == D("1843.28")
    pue, _, ewif = map(D, SITES["Texas"])
    w_switch = ia[-1] / 1000 - pue * ewif
    c_ratio = D(SITES["Iowa"][0])/pue
    assert (w_switch, c_ratio) == (D("2.09328"), D("0.90625"))
    assert ledger(D(1000), pue, w_switch, ewif)[-1] == ia[-1]
    assert ledger(D(1000), pue, w_switch+D("0.00001"), ewif)[-1] > ia[-1]
    assert abs(g_e*H - TASK_KWH) < D("1e-23")
    assert abs(g_c*GAMMA - TASK_KWH*C_NYCW) < D("1e-23")
    assert abs(thresholds(TASK_KWH, GAMMA/H)[1] - g_e) < D("1e-23")
    assert g_c > g_e and thresholds(TASK_KWH,D(0)) == (g_e,D(0))
    print(f"TX site WUE switch={w_switch}; TX/IA carbon ratio switch={c_ratio}")
    print("PASS: denominator, exact site pairs, thresholds, direction and boundary checks")


if __name__ == "__main__":
    main()
