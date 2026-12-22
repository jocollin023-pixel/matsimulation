"""LAMMPS property engines (lammps/*.py) with LAMMPS replaced.

* Single points and minimizations: ASE's EMT potential stands in for LAMMPS
  (:class:`FakeRunner`), as for the DFT engines, so the shared numerics (EOS, elastic,
  phonons, QHA, references, defects, NEB) run for real. The data file and input script
  are still written for every run.
* Dynamics: the fake writes ``log.lammps``, the trajectory dump and the heat-flux file
  in LAMMPS' formats, in LAMMPS' rotated frame, from the job's own supercell; the
  Green-Kubo test uses an Ornstein-Uhlenbeck heat flux with a known integral.
* Parsers: hand-written log and dump files of a skewed cell check the rotation back to
  the structure's frame.
"""

from __future__ import annotations

import numpy as np
import pytest

from backend.engines.workflow.adapters.analysis.mechanics import pressure_gpa
from backend.engines.workflow.adapters.lammps import basic, defects, dynamics, engine
from backend.engines.workflow.results.normalize import normalize

from . import structures as st
from .helpers import submit, upload

AL = {"pair_style": "eam/alloy", "potential_file": "Al99.eam.alloy", "elements": ["Al"]}
SETTINGS = engine.lammps_settings(
    {
        "relax_fmax": 2e-3,
        "slab_thickness": 6.0,
        "slab_vacuum": 10.0,
        "surface_miller": "1 1 1",
        "defect_min_length": 8.0,
        "neb_images": 3,
        "neb_fmax": 0.1,
    },
    AL,
)


def aluminium(a: float = 4.05):
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(a),
        ["Al"] * 4,
        [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]],
    )


def al_primitive(a: float = 4.05):
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice([[0, a / 2, a / 2], [a / 2, 0, a / 2], [a / 2, a / 2, 0]]),
        ["Al"],
        [[0, 0, 0]],
    )


# --- files in LAMMPS' formats ---------------------------------------------------------


def dump_text(
    job,
    frames: list[np.ndarray],
    columns: dict[str, list[np.ndarray]] | None = None,
    coords=("x", "y", "z"),
    steps=None,
    cells=None,
) -> str:
    """A triclinic text dump of ``job``: positions (structure frame, Å) rotated into
    LAMMPS' frame."""
    prism = job.prism()
    out = []
    for k, pos in enumerate(frames):
        cell = prism.lammps_tilt if cells is None else cells[k]
        (lx, _, _), (xy, ly, _), (xz, yz, lz) = cell
        lo = (min(0.0, xy, xz, xy + xz), max(0.0, xy, xz, xy + xz))
        lmp = prism.vector_to_lammps(np.asarray(pos))
        names = ["id", "type", *coords, *(columns or {})]
        out += [
            "ITEM: TIMESTEP",
            str(steps[k] if steps else k),
            "ITEM: NUMBER OF ATOMS",
            str(len(pos)),
            "ITEM: BOX BOUNDS xy xz yz pp pp pp",
            f"{lo[0]} {lx + lo[1]} {xy}",
            f"{min(0.0, yz)} {ly + max(0.0, yz)} {xz}",
            f"0.0 {lz} {yz}",
            "ITEM: ATOMS " + " ".join(names),
        ]
        types = [job.types.index(site.specie.symbol) + 1 for site in job.structure]
        for i in range(len(pos)):
            extra = [f"{columns[c][k][i]:.10f}" for c in (columns or {})]
            out.append(
                " ".join(
                    [str(i + 1), str(types[i]), *(f"{x:.10f}" for x in lmp[i]), *extra]
                )
            )
    return "\n".join(out) + "\n"


def log_text(header: list[str], rows: list[list[float]], blocks: int = 1) -> str:
    text = ["LAMMPS (2 Aug 2023)", "WARNING: something harmless"]
    for _ in range(blocks):
        text += [
            "Per MPI rank memory allocation (min/avg/max) = 3.1 | 3.1 | 3.1 Mbytes",
            "   " + "  ".join(header),
        ]
        text += ["  " + "  ".join(f"{v:.10g}" for v in row) for row in rows]
        text += ["Loop time of 0.1 on 1 procs for 10 steps with 4 atoms", ""]
    return "\n".join([*text, "Total wall time: 0:00:01"]) + "\n"


class FakeRunner(engine.LammpsRunner):
    """EMT in place of LAMMPS for single points and minimizations; generated files
    for dynamics."""

    def __init__(self):
        self.jobs: dict[str, engine.LammpsJob] = {}
        self.generators: dict = {}

    @staticmethod
    def _atoms(job):
        from ase.calculators.emt import EMT
        from pymatgen.io.ase import AseAtomsAdaptor

        atoms = AseAtomsAdaptor.get_atoms(job.structure)
        atoms.calc = EMT()
        return atoms

    @staticmethod
    def _result(atoms) -> dict:
        from ase.stress import voigt_6_to_full_3x3_stress
        from pymatgen.io.ase import AseAtomsAdaptor

        return {
            "energy": float(atoms.get_potential_energy()),
            "forces": atoms.get_forces().tolist(),
            "stress": voigt_6_to_full_3x3_stress(atoms.get_stress()).tolist(),
            "n_atoms": len(atoms),
            "structure": AseAtomsAdaptor.get_structure(atoms).as_dict(),
            "dir_name": None,
            "efermi": None,
            "bandgap": None,
            "charges": {},
            "magnetization": None,
        }

    def _record(self, job, name):
        from pathlib import Path

        self.jobs[name] = job
        job.write(Path.cwd() / name)  # data file and input script, as for LAMMPS

    def ground_state(self, job, name):
        self._record(job, name)
        return self._result(self._atoms(job))

    def relax(self, job, name):
        from ase.constraints import FixAtoms
        from ase.filters import FrechetCellFilter
        from ase.optimize import BFGS

        self._record(job, name)
        atoms = self._atoms(job)
        if job.fixed:
            atoms.set_constraint(FixAtoms(indices=job.fixed))
        history = []
        opt = BFGS(FrechetCellFilter(atoms) if job.cell else atoms, logfile=None)
        opt.attach(
            lambda: history.append(
                {"energy": float(atoms.get_potential_energy()), "forces": None}
            )
        )
        opt.run(fmax=job.max_force, steps=1000)
        result = self._result(atoms)
        return result["structure"], result, history

    def lammps(self, job, name):
        from pathlib import Path

        self._record(job, name)
        if name not in self.generators:
            raise engine.ToolMissing(f"No such file: LAMMPS (fake) for {name}")
        work = Path.cwd() / name
        for file, text in self.generators[name](job).items():
            (work / file).write_text(text)
        return work


@pytest.fixture
def lmp(tmp_path, monkeypatch):
    fake = FakeRunner()
    for module in (engine, dynamics):
        monkeypatch.setattr(module, "RUNNER", fake)
    work = tmp_path / "job"
    work.mkdir()
    monkeypatch.chdir(work)
    return fake


# --- settings, inputs, running --------------------------------------------------------


def test_settings_validate_the_method_and_elements():
    with pytest.raises(ValueError, match="Unsupported LAMMPS pair style"):
        engine.lammps_settings({}, {**AL, "pair_style": "reaxff"})
    with pytest.raises(ValueError, match="plain potential file name"):
        engine.lammps_settings({}, {**AL, "potential_file": "../etc/Al.eam"})
    ignored = engine.lammps_settings({}, {**AL, "pair_coeff": "* * evil"})
    assert "pair_coeff" not in ignored and ignored["kappa_method"] == "green_kubo"
    from pymatgen.core import Lattice, Structure

    nial = Structure(Lattice.cubic(2.88), ["Ni", "Al"], [[0, 0, 0], [0.5, 0.5, 0.5]])
    with pytest.raises(ValueError, match="no parameters for Ni"):
        engine.make_job(nial, SETTINGS)
    funcfl = engine.lammps_settings(
        {}, {"pair_style": "eam", "potential_file": "Ni_u3.eam", "elements": []}
    )
    with pytest.raises(ValueError, match="one element"):
        engine.make_job(nial, funcfl).pair_lines()


def test_input_script_and_triclinic_data_file(tmp_path):
    job = engine.make_job(al_primitive(), SETTINGS, "relax", cell=True)
    script = job.script()
    assert (
        script.count("fix relaxbox all box/relax tri 0.0 vmax 0.001")
        == engine.BOX_RELAX_CYCLES
    )
    assert "units metal" in script and "pair_coeff * * Al99.eam.alloy Al" in script
    assert (
        "min_modify norm max" in script and "minimize 0.0 0.002 10000 100000" in script
    )
    assert script.rstrip().endswith(engine.FINAL)
    job.write(tmp_path)
    data = (tmp_path / engine.DATA_NAME).read_text()
    assert "xy xz yz" in data and "1 atom types" in data and "Masses" in data
    fixed = engine.make_job(aluminium(), SETTINGS, "relax", fixed=[0, 2]).script()
    assert (
        "group frozen id 1 3" in fixed
        and "fix freeze frozen setforce 0.0 0.0 0.0" in fixed
    )
    assert (
        engine.make_job(aluminium(), SETTINGS).script().rstrip().endswith(engine.FINAL)
    )


def test_missing_lammps_and_potential_are_named(monkeypatch, tmp_path):
    monkeypatch.setattr(engine.shutil, "which", lambda name: None)
    with pytest.raises(engine.ToolMissing, match="LAMMPS \\(lmp\\) was not found"):
        engine.command()
    monkeypatch.delenv("LAMMPS_POTENTIALS", raising=False)
    with pytest.raises(engine.ToolMissing, match="LAMMPS_POTENTIALS is not set"):
        engine.check_potential(SETTINGS)
    monkeypatch.setenv("LAMMPS_POTENTIALS", str(tmp_path))
    with pytest.raises(engine.ToolMissing, match="Al99.eam.alloy is not in"):
        engine.check_potential(SETTINGS)
    (tmp_path / "Al99.eam.alloy").write_text("")
    engine.check_potential(SETTINGS)


def test_log_and_dump_of_a_skewed_cell_rotate_back(tmp_path):
    s = al_primitive()
    job = engine.make_job(s, SETTINGS, "single")
    prism = job.prism()
    forces = np.array([[0.1, -0.2, 0.3]])
    # eV/Å³
    stress = np.array(
        [[0.01, 0.002, -0.003], [0.002, -0.02, 0.004], [-0.003, 0.004, 0.005]]
    )
    pressure_lmp = prism.rot_mat.T @ (-stress / engine.BAR_TO_EV_A3) @ prism.rot_mat
    p = pressure_lmp
    header = [
        "Step",
        "PotEng",
        "KinEng",
        "TotEng",
        "Temp",
        "Press",
        "Volume",
        "Pxx",
        "Pyy",
        "Pzz",
        "Pxy",
        "Pxz",
        "Pyz",
    ]
    (tmp_path / engine.LOG_NAME).write_text(
        log_text(
            header,
            [
                [
                    0,
                    -3.36,
                    0,
                    -3.36,
                    0,
                    0,
                    s.volume,
                    p[0, 0],
                    p[1, 1],
                    p[2, 2],
                    p[0, 1],
                    p[0, 2],
                    p[1, 2],
                ]
            ],
            blocks=2,
        )
    )
    lmp_forces = prism.vector_to_lammps(forces)
    (tmp_path / engine.FINAL_DUMP).write_text(
        dump_text(
            job,
            [s.cart_coords],
            {
                "fx": [lmp_forces[:, 0]],
                "fy": [lmp_forces[:, 1]],
                "fz": [lmp_forces[:, 2]],
            },
        )
    )
    result = engine.read_result(tmp_path, job)
    assert result["energy"] == pytest.approx(-3.36)
    np.testing.assert_allclose(result["forces"], forces, atol=1e-8)
    np.testing.assert_allclose(result["stress"], stress, atol=1e-9)
    out = engine.as_structure(result["structure"])
    np.testing.assert_allclose(out.lattice.matrix, s.lattice.matrix, atol=1e-8)
    np.testing.assert_allclose(out.cart_coords, s.cart_coords, atol=1e-7)
    assert len(engine.thermo_blocks(tmp_path / engine.LOG_NAME)) == 2
    assert pressure_gpa(result["stress"]) == pytest.approx(
        -(0.01 - 0.02 + 0.005) / 3 * 160.21766208
    )


def test_box_relax_cell_comes_from_the_dump(tmp_path):
    s = al_primitive()
    job = engine.make_job(s, SETTINGS, "relax", cell=True)
    prism = job.prism()
    scaled = prism.lammps_tilt * 1.02
    (tmp_path / "d.dump").write_text(
        dump_text(job, [s.cart_coords * 1.02], cells=[scaled])
    )
    out = engine.frame_structure(engine.read_dump(tmp_path / "d.dump")[0], job, prism)
    assert out.volume == pytest.approx(s.volume * 1.02**3, rel=1e-8)


# --- structural, mechanical, vibrational ----------------------------------------------


def test_relax_and_static_are_summary_documents(lmp):
    doc = basic.lammps_relax.original(aluminium(4.2).as_dict(), SETTINGS)
    summary = normalize("summary", doc)
    assert summary["program"] == "lammps" and summary["lattice"]["a"] < 4.1
    assert normalize("convergence", doc) and "Al99.eam.alloy" in doc["method"]
    assert lmp.jobs["relax"].cell and "box/relax" in lmp.jobs["relax"].script()
    static = normalize(
        "summary", basic.lammps_static.original(aluminium().as_dict(), SETTINGS)
    )
    assert static["energy_ev"] < 0 and static["bandgap_ev"] is None


def test_eos_elastic_and_phonons(lmp):
    settings = {
        **SETTINGS,
        "eos_points": 7,
        "eos_strain": 0.04,
        "phonon_min_length": 7.0,
    }
    eos = normalize("eos", basic.lammps_eos.original(aluminium().as_dict(), settings))
    assert eos
    elastic = normalize(
        "elastic", basic.lammps_elastic.original(aluminium().as_dict(), settings)
    )
    assert elastic
    phonons = normalize(
        "phonons", basic.lammps_phonons.original(aluminium().as_dict(), settings)
    )
    assert phonons
    assert any(name.startswith("eos_") for name in lmp.jobs) and any(
        name.startswith("elastic_") for name in lmp.jobs
    )


def test_formation_cohesive_and_surface_energy(lmp):
    e = normalize(
        "energetics", basic.lammps_energetics.original(aluminium().as_dict(), SETTINGS)
    )
    assert e["formation_energy_ev_per_atom"] == pytest.approx(0.0, abs=1e-2)
    assert e["cohesive_energy_ev_per_atom"] > 2.0
    atom = lmp.jobs["atom_Al"].structure
    assert len(atom) == 1 and atom.lattice.a == pytest.approx(engine.ISOLATED_BOX)
    surf = normalize(
        "surface", basic.lammps_surface.original(aluminium().as_dict(), SETTINGS)
    )
    assert 0.2 < surf["surface_energy_j_per_m2"] < 2.0
    assert any("no work function" in w for w in surf["warnings"])


def test_quasi_harmonic_thermal_expansion(lmp):
    settings = {
        **SETTINGS,
        "phonon_min_length": 7.0,
        "qha_points": 5,
        "qha_strain": 0.03,
        "thermal_t_max": 400.0,
    }
    thermal = normalize(
        "thermal", basic.lammps_qha.original(aluminium().as_dict(), settings)
    )
    t = np.asarray(thermal["temperature_k"])
    assert np.asarray(thermal["thermal_expansion_per_k"])[np.argmin(abs(t - 300))] > 0


# --- dynamics -------------------------------------------------------------------------

MD_HEADER = [
    "Step",
    "Time",
    "Temp",
    "PotEng",
    "KinEng",
    "TotEng",
    "Econserve",
    "Press",
    "Volume",
]


def md_files(job, n_frames=40, diffusion=0.02, seed=1):
    rng = np.random.default_rng(seed)
    base = job.structure.cart_coords
    steps = [k * 100 for k in range(n_frames)]
    frames = [
        base
        + rng.normal(0, 0.05, base.shape)
        + np.sqrt(diffusion * k) * rng.normal(0, 1, base.shape)
        for k in range(n_frames)
    ]
    rows = [
        [
            k * 10,
            k * 0.01,
            300 + rng.normal(0, 5),
            -3.36 * len(base),
            0.039 * len(base),
            -3.32 * len(base),
            -3.32 * len(base) + 1e-5 * k,
            0,
            job.structure.volume,
        ]
        for k in range(n_frames * 10)
    ]
    return {
        engine.TRAJ_DUMP: dump_text(
            job, frames, coords=("xu", "yu", "zu"), steps=steps
        ),
        engine.LOG_NAME: log_text(MD_HEADER, rows),
    }


def test_molecular_dynamics_scripts_and_analysis(lmp):
    lmp.generators["md"] = md_files
    settings = {
        **SETTINGS,
        "md_min_length": 8.0,
        "md_steps": 4000,
        "md_timestep": 1.0,
        "md_equilibration": 0.1,
    }
    md = normalize("md", dynamics.lammps_md.original(aluminium().as_dict(), settings))
    assert (
        md["n_atoms"] == 32
        and md["timestep_fs"] == pytest.approx(1.0)
        and "LAMMPS" in md["method"]
    )
    assert md["time_ps"][1] == pytest.approx(0.01)
    script = lmp.jobs["md"].script()
    assert (
        "fix integrate all nvt temp 300 300 0.1" in script
        and "dump traj all custom 100 traj.dump" in script
    )
    assert (
        "velocity all create 300 4928459 mom yes rot yes dist gaussian" in script
        and "run 4000" in script
    )
    npt = dynamics.md_job(
        aluminium(), {**settings, "md_ensemble": "NPT_I", "md_pressure": 1.5}
    )
    assert "iso 15000 15000 1" in npt.script() and npt.cell
    assert (
        "fix integrate all nve"
        in dynamics.md_job(aluminium(), {**settings, "md_ensemble": "NVE"}).script()
    )
    with pytest.raises(ValueError, match="Unknown ensemble"):
        dynamics.md_job(aluminium(), {**settings, "md_ensemble": "NPH"})


def ornstein_uhlenbeck(
    n: int, dt: float, tau: float, amplitude: float, seed: int = 3
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    decay = np.exp(-dt / tau)
    kick = np.sqrt(amplitude * (1 - decay**2))
    x = np.empty((n, 3))
    x[0] = rng.normal(0, np.sqrt(amplitude), 3)
    noise = rng.normal(0, 1, (n, 3)) * kick
    for i in range(1, n):
        x[i] = x[i - 1] * decay + noise[i]
    return x


def test_green_kubo_recovers_a_known_integral():
    dt, tau, amp, volume, temp = 0.01, 0.2, 4.0, 1000.0, 300.0
    flux = ornstein_uhlenbeck(200000, dt, tau, amp)
    gk = dynamics.green_kubo(flux, dt, volume, temp, correlation_ps=1.5)
    expected = amp * tau / (volume * dynamics.KB_EV * temp**2) * dynamics.GK_UNIT_W_MK
    np.testing.assert_allclose(gk["kappa_w_per_mk"], [expected] * 3, rtol=0.15)
    assert gk["time_ps"][0] == 0 and gk["running_w_per_mk"]["x"][0] == 0
    assert len(gk["time_ps"]) <= dynamics.MAX_SERIES + 1


def test_green_kubo_thermal_conductivity_engine(lmp):
    def files(job):
        flux = ornstein_uhlenbeck(40000, 0.01, 0.2, 4.0)
        lines = [
            "# Time-averaged data for fix heat",
            "# TimeStep c_flux[1] c_flux[2] c_flux[3]",
        ]
        lines += [
            f"{(k + 1) * 5} {x:.8g} {y:.8g} {z:.8g}" for k, (x, y, z) in enumerate(flux)
        ]
        rows = [
            [k * 1000, 310.0, -100.0, 1.0, -99.0, 0.0, job.structure.volume]
            for k in range(5)
        ]
        return {
            dynamics.HEAT_FLUX_FILE: "\n".join(lines) + "\n",
            engine.LOG_NAME: log_text(
                ["Step", "Temp", "PotEng", "KinEng", "TotEng", "Press", "Volume"],
                rows,
                blocks=2,
            ),
        }

    lmp.generators["heat_flux"] = files
    settings = {
        **SETTINGS,
        "gk_min_length": 8.0,
        "gk_steps": 200000,
        "gk_sample": 5,
        "md_timestep": 2.0,
        "gk_correlation_ps": 1.0,
    }
    doc = dynamics.lammps_thermal_conductivity.original(aluminium().as_dict(), settings)
    kappa = normalize("thermal_conductivity", doc)
    assert (
        kappa["temperature_k"] == [310.0]
        and kappa["n_atoms"] == 32
        and "Green-Kubo" in kappa["method"]
    )
    volume = 8 * aluminium().volume
    expected = 4.0 * 0.2 / (volume * dynamics.KB_EV * 310.0**2) * dynamics.GK_UNIT_W_MK
    assert kappa["kappa_average_w_per_mk"][0] == pytest.approx(expected, rel=0.3)
    script = lmp.jobs["heat_flux"].script()
    assert "compute stressatom all centroid/stress/atom NULL virial" in script
    assert "compute flux all heat/flux keatom peatom stressatom" in script
    assert (
        "fix heat all ave/time 5 1 5 c_flux[1] c_flux[2] c_flux[3] file heatflux.dat"
        in script
    )
    assert "run 200000" in script and "unfix equilibrate" in script


def test_boltzmann_method_names_missing_phono3py(lmp, monkeypatch):
    import builtins

    real = builtins.__import__

    def no_phono3py(name, *args, **kwargs):
        if name.startswith("phono3py"):
            raise ImportError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_phono3py)
    with pytest.raises(engine.ToolMissing, match="phono3py"):
        dynamics.lammps_thermal_conductivity.original(
            aluminium().as_dict(), {**SETTINGS, "kappa_method": "bte"}
        )


# --- defects --------------------------------------------------------------------------


def test_neutral_point_defects(lmp):
    out = normalize(
        "defects", defects.lammps_defects.original(aluminium().as_dict(), SETTINGS)
    )
    vac = next(d for d in out["defects"] if d["label"] == "V_Al")
    assert [s["charge"] for s in vac["charge_states"]] == [0] and out[
        "supercell_atoms"
    ] == 32
    assert 0.3 < vac["formation_energy_ev"] < 1.5
    assert "density_difference" not in vac["charge_states"][0]
    assert any("neutral defects only" in n for n in out["notes"])
    assert not any("spin-polarized" in n for n in out["notes"])


def test_vacancy_migration(lmp):
    out = normalize(
        "migration", defects.lammps_migration.original(aluminium().as_dict(), SETTINGS)
    )
    (path,) = out["paths"]
    assert 0.2 < path["barrier_ev"] < 1.5 and "LAMMPS" in out["method"]


# --- planning and workflow building ---------------------------------------------------


def lammps_req(mid, properties, method="sw_si", **params):
    return {
        "material_id": mid,
        "program_id": "lammps",
        "properties": properties,
        "method_id": method,
        "profile_id": "custom" if params else "standard",
        "parameters": params,
    }


@pytest.mark.parametrize(
    "props,stages",
    [
        (
            [
                "relaxation",
                "static",
                "eos",
                "elastic",
                "phonons",
                "formation_energy",
                "surfaces",
            ],
            ["relax", "static", "eos", "elastic", "phonons", "energetics", "surface"],
        ),
        (
            [
                "thermal_expansion",
                "thermal_conductivity",
                "molecular_dynamics",
                "point_defects",
                "migration_barrier",
            ],
            ["relax", "qha", "thermal_conductivity", "md", "defects", "migration"],
        ),
    ],
)
def test_every_property_plans_and_builds(auth_client, catalog, gateway, props, stages):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    body = client.post(
        "/api/v1/calculations/plan/", lammps_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    assert sorted(s["key"] for s in body["plan"]["stages"]) == sorted(stages)
    assert all(s["core_hours"] > 0 for s in body["plan"]["stages"])
    resp = submit(client, lammps_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert sorted(j.name for j in flow.jobs) == sorted(stages)
    last = next(j for j in flow.jobs if j.name == stages[-1])
    assert (
        last.function_args[1]["pair_style"] == "sw"
        and last.function_args[1]["potential_file"] == "Si.sw"
    )


def test_potential_must_cover_every_element(auth_client, catalog):
    client, _ = auth_client()
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    body = client.post(
        "/api/v1/calculations/validate/",
        lammps_req(mid, ["static"], "eam_al_mishin"),
        format="json",
    ).json()
    assert body["valid"] is False
    assert any(
        "Al99.eam.alloy has no parameters for Si" in e["message"]
        for e in body["errors"]
    )
    ok = client.post(
        "/api/v1/calculations/validate/",
        lammps_req(mid, ["static"], "tersoff_sic"),
        format="json",
    ).json()
    assert ok["valid"] is True, ok


def test_cluster_check_lists_the_default_potentials():
    import importlib.util
    from pathlib import Path

    from backend.engines.workflow.adapters.lammps.catalog import METHODS

    path = (
        Path(__file__).resolve().parents[2]
        / "scripts"
        / "deploy"
        / "check_cluster_side.py"
    )
    spec = importlib.util.spec_from_file_location("check_cluster_side_lammps", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert set(module.LAMMPS_POTENTIALS) == {
        m["program_settings"]["potential_file"] for m in METHODS
    }
