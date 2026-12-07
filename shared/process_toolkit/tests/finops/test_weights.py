from process_toolkit.finops.weights import (
    WEIGHTING_PRESETS,
    apply_weight_updates,
    resolve_weights,
)


def test_every_preset_sums_to_100_percent():
    """CONFIRMED AS A REAL BUG: the "equal" preset's capability_weights
    literal summed to 99.96%, not the 100.0% its own file-level comment
    promised, before resolve_weights()'s own normalization masked it."""
    for name, preset in WEIGHTING_PRESETS.items():
        cap_sum = round(sum(preset["capability_weights"].values()), 1)
        sc_sum = round(sum(preset["scorecard_area_weights"].values()), 1)
        assert cap_sum == 100.0, f"{name} capability_weights sums to {cap_sum}, not 100.0"
        assert sc_sum == 100.0, f"{name} scorecard_area_weights sums to {sc_sum}, not 100.0"


def test_capability_override_lands_on_the_exact_requested_value():
    """CONFIRMED AS A REAL BUG: requesting 25.0% on a capability that
    previously had 9% used to land at 21.57%, because the override was
    merged into the pool before a global renormalization that divided
    the override itself by the new, larger raw total."""
    data = {}
    apply_weight_updates(data, capability_updates={"Rate Optimization": 25.0})
    resolved = resolve_weights(data)
    assert resolved["capability_weights"]["Rate Optimization"] == 25.0
    assert round(sum(resolved["capability_weights"].values()), 1) == 100.0


def test_domain_override_lands_close_to_the_exact_requested_value():
    """CONFIRMED AS A REAL BUG: requesting 50.0% on a domain used to land
    at 41.7% for the same reason as the capability-level bug above."""
    data = {}
    apply_weight_updates(data, domain_updates={"optimize_usage_and_cost": 50.0})
    resolved = resolve_weights(data)
    # Allow a small rounding-cascade tolerance (domain pin -> per-capability
    # scale -> capability-level re-normalize) -- the old bug was off by 8.3
    # points (41.7 vs 50.0), this is a sub-0.5-point rounding artifact.
    assert abs(resolved["domain_weights"]["optimize_usage_and_cost"] - 50.0) < 0.5
    assert round(sum(resolved["domain_weights"].values()), 1) == 100.0


def test_zero_weight_capability_override_is_honored_exactly():
    data = {}
    apply_weight_updates(data, capability_updates={"Sustainability": 0.0})
    resolved = resolve_weights(data)
    assert resolved["capability_weights"]["Sustainability"] == 0.0
    assert round(sum(resolved["capability_weights"].values()), 1) == 100.0


def test_legacy_2024_capability_aliases_resolve_to_2026_canonical_names():
    data = {}
    apply_weight_updates(
        data,
        capability_updates={"Cloud Sustainability": 0.0, "Workload Optimization": 15.0},
    )
    resolved = resolve_weights(data)
    assert resolved["capability_weights"]["Sustainability"] == 0.0
    assert resolved["capability_weights"]["Usage Optimization"] == 15.0
    assert round(sum(resolved["capability_weights"].values()), 1) == 100.0


def test_applying_a_named_preset_verbatim_is_not_marked_custom():
    """CONFIRMED AS A REAL BUG: applying any preset other than
    "enterprise_default" (e.g. "equal") used to unconditionally set
    is_custom=True even with zero manual edits on top of it."""
    for preset_name in WEIGHTING_PRESETS:
        data = {}
        apply_weight_updates(data, preset=preset_name)
        resolved = resolve_weights(data)
        assert resolved["is_custom"] is False, f"preset={preset_name} wrongly marked custom"
        assert resolved["preset"] == preset_name


def test_manual_edit_on_top_of_a_named_preset_is_marked_custom():
    data = {}
    apply_weight_updates(data, preset="regulated_banking")
    apply_weight_updates(data, capability_updates={"Rate Optimization": 25.0})
    resolved = resolve_weights(data)
    assert resolved["is_custom"] is True
