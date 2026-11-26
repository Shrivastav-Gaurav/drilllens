from src.llm import Usage
from src.query.filters import Filters, ParsedFilters, clean_filters, matches
from src.query.retrieval import Hit, RetrievalConfig, run_retrieval

WELLS = {"Synth A-01", "Synth C-03"}
FORMS = {"Ravel Shale", "Torvik Sandstone", "Hesk Limestone"}


def parsed(**kw):
    base = dict(well=None, formation=None, depth_min_m=None, depth_max_m=None)
    base.update(kw)
    return ParsedFilters(**base)


def test_clean_maps_partial_names_to_known_values():
    f = clean_filters(parsed(well="A-01", formation="ravel"), WELLS, FORMS)
    assert f.well == "Synth A-01" and f.formation == "Ravel Shale"


def test_clean_drops_unknown_well_instead_of_filtering_on_it():
    assert clean_filters(parsed(well="Synth F-06"), WELLS, FORMS).well is None


def test_clean_drops_ambiguous_partial_match():
    assert clean_filters(parsed(formation="s"), WELLS, FORMS).formation is None


def test_clean_swaps_reversed_depths_and_drops_negative():
    f = clean_filters(parsed(depth_min_m=2500, depth_max_m=2000), WELLS, FORMS)
    assert (f.depth_min_m, f.depth_max_m) == (2000, 2500)
    assert clean_filters(parsed(depth_min_m=-5), WELLS, FORMS).depth_min_m is None


def test_empty_filters_are_empty():
    assert clean_filters(parsed(), WELLS, FORMS).is_empty()


META = {"well": "Synth A-01", "formation": "Ravel Shale", "depth_from_m": 2000.0, "depth_to_m": 2100.0}


def test_matches_on_well_and_formation():
    assert matches(META, Filters(well="Synth A-01", formation="Ravel Shale"))
    assert not matches(META, Filters(well="Synth C-03"))


def test_matches_when_depth_range_overlaps_report_interval():
    assert matches(META, Filters(depth_min_m=2050, depth_max_m=2050))   # single depth inside
    assert matches(META, Filters(depth_min_m=1900, depth_max_m=2010))   # overlaps the top
    assert not matches(META, Filters(depth_min_m=2200))                 # entirely below
    assert not matches(META, Filters(depth_max_m=1999))                 # entirely above


def test_filters_parsed_once_and_passed_to_both_searches():
    calls = []

    def search(q, n, filters=None):
        calls.append(filters)
        return [Hit(report_id="R", parent_id="R::p0", text="t", score=1, node_id="R::p0::c0")]

    def parser(q):
        return Filters(well="Synth A-01"), Usage(model="small", cost_usd=0.001, latency_s=0.1)

    cfg = RetrievalConfig(name="t", hybrid=True, filters=True)
    out = run_retrieval("q", cfg, vector=search, bm25=search, parse_filters=parser)
    assert calls == [Filters(well="Synth A-01")] * 2
    assert out.cost_usd == 0.001
    assert out.notes["filters"] == {"well": "Synth A-01"}


def test_filters_off_never_calls_the_parser():
    def parser(q):
        raise AssertionError("parser should not be called")

    run_retrieval("q", RetrievalConfig(name="t"), vector=lambda q, n, filters=None: [],
                  bm25=lambda q, n, filters=None: [], parse_filters=parser)
