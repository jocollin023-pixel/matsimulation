"""Pure unit tests for the workflow engine, backend/engines/workflow (no Django
views)."""

import pytest

from backend.engines.workflow.adapters.vasp import catalog
from backend.engines.workflow.adapters.vasp.adapter import (
    displacements_per_site,
    kpoint_count,
    phonon_supercell,
)
from backend.engines.workflow.parameters import (
    resolve_defaults,
    schema_for,
    validate_parameters,
    validate_schema,
)
from backend.engines.workflow.structures import (
    StructureError,
    content_hash,
    detect_format,
    parse_structure,
)

from . import structures as st

SCHEMA = catalog.PROGRAM["parameter_schema"]


def test_seed_catalog_is_internally_consistent():
    assert validate_schema(SCHEMA) == []
    keys = {s["key"] for s in SCHEMA}
    for profile in catalog.PROFILES:
        assert set(profile["defaults"]) <= keys
    for prop in catalog.PROPERTIES:
        # nothing validated before Phase 3
        assert prop["validation_status"] != "validated"


def test_schema_for_and_defaults():
    keys = [s["key"] for s in schema_for(SCHEMA, ["phonons"])]
    assert (
        "phonon_min_length" in keys
        and "band_line_density" not in keys
        and "relax_first" not in keys
    )
    defaults = resolve_defaults(schema_for(SCHEMA, ["dos"]), {"encut": 600})
    assert defaults["encut"] == 600 and defaults["dos_kspacing"] == 0.2


def test_validate_parameters_types():
    schema = schema_for(SCHEMA, ["band_structure"])
    defaults = resolve_defaults(schema, {})
    ok = validate_parameters(
        schema, defaults, {"encut": 600, "band_line_density": 30.0}
    )
    assert (
        ok.ok and ok.values["encut"] == 600.0 and ok.values["band_line_density"] == 30
    )
    bad = validate_parameters(schema, defaults, {"encut": float("nan"), "ispin": True})
    assert {e.field for e in bad.errors} == {"parameters.encut", "parameters.ispin"}
    assert not validate_parameters(schema, defaults, "not a dict").ok


def test_vasp_kpoint_rule():
    assert kpoint_count((1.157, 1.157, 1.157), 0.25) == 125  # Si conventional, 2π/5.43
    assert kpoint_count((0.05, 0.05, 0.05), 0.5) == 1
    assert phonon_supercell((5.43, 5.43, 5.43), 12) == (3, 3, 3)
    assert [displacements_per_site(n) for n in (227, 139, 2)] == [1, 2, 3]


def test_detect_format():
    assert detect_format("x.CIF") == "cif"
    assert detect_format("C:\\data\\POSCAR") == "poscar"
    with pytest.raises(StructureError):
        detect_format("structure.xyz")


def test_content_hash_ignores_site_order_but_not_geometry():
    s = st.rocksalt()
    reordered = s.copy()
    reordered.sort(key=lambda site: site.specie.symbol, reverse=True)
    assert content_hash(s) == content_hash(reordered)
    strained = s.copy()
    strained.apply_strain(0.001)
    assert content_hash(s) != content_hash(strained)


def test_parse_structure_facts():
    parsed = parse_structure("si.cif", st.cif(st.silicon()))
    assert parsed.facts.n_sites == 8 and parsed.facts.spacegroup_number == 227
    assert parsed.facts.n_inequivalent_sites == 1
    assert parsed.facts.reciprocal_abc[0] == pytest.approx(
        2 * 3.14159265 / 5.43, rel=1e-4
    )
