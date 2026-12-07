from datetime import date

from rentscraper.analysis import availability_flags, enrich, is_shortlisted
from rentscraper.models import ENTIRE, SHARED, TIER_OTHER, TIER_SHARED, TIER_FULL, TIER_SOFA, Listing

TODAY = date(2026, 11, 16)
START, END = date(2027, 1, 1), date(2027, 5, 31)

BALLSBRIDGE = (53.3300, -6.2320)
FAR_AWAY = (53.2800, -6.4500)  # ~15 km out


def make(**kw):
    base = dict(source="myhome", source_id=kw.pop("sid", "1"), url="https://example.test/1", title="Test listing",
                accommodation=ENTIRE, address="Test Road, Ballsbridge, Dublin 4")
    base.update(kw)
    return Listing(**base)


def test_entire_property_cost_per_person(cfg):
    l = enrich(make(rent_monthly_eur=2700, bedrooms=3, latitude=BALLSBRIDGE[0], longitude=BALLSBRIDGE[1]), cfg, TODAY)
    assert l.cost_per_person_eur == 900
    assert l.total_monthly_for_group_eur == 2700
    assert l.tier == TIER_FULL
    assert l.tier_label == "3+ bed entire property"
    assert l.within_budget is True
    assert l.area.startswith("Ballsbridge")
    assert set(l.distances_km) == {"AWS Ballsbridge", "Dogpatch Labs"}


def test_shared_room_cost_is_per_room(cfg):
    l = enrich(make(rent_monthly_eur=900, accommodation=SHARED, bedrooms=4), cfg, TODAY)
    assert l.cost_per_person_eur == 900
    assert l.total_monthly_for_group_eur == 2700
    assert l.tier == TIER_SHARED
    assert any("3 rooms needed" in n for n in l.notes)


def test_shared_rooms_left_out_unless_switched_on(cfg):
    l = enrich(make(rent_monthly_eur=900, accommodation=SHARED), cfg, TODAY)
    assert l.within_budget and not is_shortlisted(l, cfg)
    cfg["search"]["include_shared"] = True
    assert is_shortlisted(l, cfg)


def test_budget_filter_rejects_over_3000(cfg):
    l = enrich(make(rent_monthly_eur=3001, bedrooms=3), cfg, TODAY)
    assert l.within_budget is False
    assert not is_shortlisted(l, cfg)


def test_shared_room_over_1000_rejected(cfg):
    l = enrich(make(rent_monthly_eur=1050, accommodation=SHARED), cfg, TODAY)
    assert l.within_budget is False


def test_two_bed_is_sofa_bed_option_for_three(cfg):
    two = enrich(make(sid="2", rent_monthly_eur=2400, bedrooms=2), cfg, TODAY)
    one = enrich(make(sid="1", rent_monthly_eur=1600, bedrooms=1), cfg, TODAY)
    studio = enrich(make(sid="0", rent_monthly_eur=1400, bedrooms=0, property_type="Studio"), cfg, TODAY)
    assert two.tier == TIER_SOFA and is_shortlisted(two, cfg)
    assert two.tier_label == "2 bed entire property (sofa bed needed)"
    assert one.tier == TIER_OTHER and not is_shortlisted(one, cfg)
    assert studio.tier == TIER_OTHER and not is_shortlisted(studio, cfg)  # studios only count for two people


def two_people(cfg):
    cfg["search"].update(occupants=2, max_total_monthly_rent_eur=2000, max_per_person_monthly_eur=1000)
    return cfg


def test_one_bed_and_studio_are_sofa_bed_option_for_two(cfg):
    two_people(cfg)
    one = enrich(make(sid="1", rent_monthly_eur=1600, bedrooms=1), cfg, TODAY)
    studio = enrich(make(sid="0", rent_monthly_eur=1600, bedrooms=0, property_type="Studio"), cfg, TODAY)
    assert one.tier == TIER_SOFA and is_shortlisted(one, cfg)
    assert one.tier_label == "1 bed entire property (sofa bed needed)"
    assert studio.tier == TIER_SOFA and is_shortlisted(studio, cfg)
    assert any(n.startswith("Studio – one room") for n in studio.notes)
    assert studio.score < one.score  # a separate bedroom ranks higher


def test_studio_detected_from_text_when_bedrooms_unknown(cfg):
    two_people(cfg)
    l = enrich(make(source="daft", accommodation="unknown", rent_monthly_eur=1500, title="Studio apartment, Ringsend"), cfg, TODAY)
    assert l.tier == TIER_SOFA


def test_studios_and_sofa_bed_can_be_switched_off(cfg):
    two_people(cfg)
    cfg["search"]["sofa_bed_includes_studios"] = False
    studio = enrich(make(sid="0", rent_monthly_eur=1400, bedrooms=0), cfg, TODAY)
    assert studio.tier == TIER_OTHER and not is_shortlisted(studio, cfg)
    cfg["search"]["sofa_bed_fallback"] = False
    one = enrich(make(sid="1", rent_monthly_eur=1600, bedrooms=1), cfg, TODAY)
    assert one.tier == TIER_OTHER and not is_shortlisted(one, cfg)


def four_people(cfg, stretch=10):
    cfg["search"].update(occupants=4, max_total_monthly_rent_eur=4000, max_per_person_monthly_eur=1000,
                         budget_stretch_pct=stretch, sofa_bed_fallback=True)
    return cfg


def test_tiers_follow_group_size(cfg):
    four_people(cfg)
    full = enrich(make(sid="4", rent_monthly_eur=3600, bedrooms=4), cfg, TODAY)
    three = enrich(make(sid="3", rent_monthly_eur=3400, bedrooms=3), cfg, TODAY)
    two = enrich(make(sid="2", rent_monthly_eur=2400, bedrooms=2), cfg, TODAY)
    shared = enrich(make(sid="s", rent_monthly_eur=900, accommodation=SHARED), cfg, TODAY)
    assert full.tier == TIER_FULL and full.cost_per_person_eur == 900
    assert three.tier == TIER_SOFA and three.tier_label == "3 bed entire property (sofa bed needed)"
    assert any("sofa bed" in n for n in three.notes)
    assert two.tier == TIER_OTHER and not is_shortlisted(two, cfg)
    assert shared.total_monthly_for_group_eur == 3600 and any("4 rooms needed" in n for n in shared.notes)


def test_budget_stretch(cfg):
    four_people(cfg, stretch=10)
    at_target = enrich(make(sid="a", rent_monthly_eur=4000, bedrooms=4), cfg, TODAY)
    stretch = enrich(make(sid="b", rent_monthly_eur=4400, bedrooms=4), cfg, TODAY)
    over = enrich(make(sid="c", rent_monthly_eur=4401, bedrooms=4), cfg, TODAY)
    assert at_target.within_budget and not any("Above the" in n for n in at_target.notes)
    assert stretch.within_budget and is_shortlisted(stretch, cfg)
    assert any("Above the €4,000 target by about €400" in n for n in stretch.notes)
    assert stretch.score < at_target.score
    assert over.within_budget is False and not is_shortlisted(over, cfg)


def test_room_ad_on_general_site_is_classified_shared(cfg):
    l = enrich(make(source="daft", rent_monthly_eur=850, bedrooms=1, title="Double room to rent in house share"), cfg, TODAY)
    assert l.accommodation == SHARED


def test_score_prefers_three_bed_close_and_cheap(cfg):
    a = enrich(make(sid="a", rent_monthly_eur=2600, bedrooms=3, latitude=BALLSBRIDGE[0], longitude=BALLSBRIDGE[1]), cfg, TODAY)
    b = enrich(make(sid="b", rent_monthly_eur=2600, bedrooms=2, latitude=BALLSBRIDGE[0], longitude=BALLSBRIDGE[1]), cfg, TODAY)
    c = enrich(make(sid="c", rent_monthly_eur=2600, bedrooms=3, address="Somewhere", latitude=FAR_AWAY[0], longitude=FAR_AWAY[1]), cfg, TODAY)
    assert a.score > b.score
    assert a.score > c.score
    assert not is_shortlisted(c, cfg)  # beyond max_distance_km


def test_no_price_means_no_score(cfg):
    l = enrich(make(rent_monthly_eur=None, bedrooms=3), cfg, TODAY)
    assert l.score is None and l.within_budget is None and not is_shortlisted(l, cfg)


def test_late_availability_excluded_from_shortlist(cfg):
    l = enrich(make(source="spotahome", rent_monthly_eur=2500, bedrooms=3, available_from="2027-11-22"), cfg, TODAY)
    assert not is_shortlisted(l, cfg)


# --- availability flags ---------------------------------------------------

def flags(**kw):
    return availability_flags(make(**kw), START, END, TODAY)


def test_flag_available_after_start():
    f = flags(available_from="2027-03-02")
    assert any(x.startswith("Available only from 02 Mar 2027") for x in f)


def test_flag_until_spring():
    f = flags(description="** Short Term Rental - Available till Spring 2027 ** Lovely cottage")
    assert any("until spring 2027" in x for x in f)


def test_flag_until_specific_month():
    f = flags(description="Available until March 2027 only.")
    assert any(x.startswith("Available only until") for x in f)


def test_flag_minimum_12_month_lease():
    f = flags(description="Minimum 12 month lease required. References essential.")
    assert any(x.startswith("Minimum lease appears to be 12") for x in f)


def test_flag_one_year_lease():
    f = flags(description="Offered on a 1 year lease.")
    assert any("12 months" in x for x in f)


def test_six_month_minimum_flagged_but_five_not():
    assert any("Minimum lease" in x for x in flags(description="minimum of 6 months"))
    assert not any("Minimum lease" in x for x in flags(description="minimum 5 months", available_from="2027-01-01"))


def test_flag_long_term():
    f = flags(description="Long term let only, professionals preferred")
    assert any("long-term" in x for x in f)


def test_flag_available_now_on_standard_site():
    f = flags(description="Available now. Fully furnished.")
    assert any(x.startswith("Available now") for x in f)


def test_early_availability_not_flagged_on_mid_term_platform():
    f = flags(source="spotahome", available_from="2026-11-16")
    assert f == []


def test_unknown_availability_flagged():
    f = flags(description="Bright apartment close to the DART.")
    assert any("not stated" in x for x in f)


def test_short_term_note():
    l = make(description="Short-term let considered")
    availability_flags(l, START, END, TODAY)
    assert any("short/flexible" in n for n in l.notes)
