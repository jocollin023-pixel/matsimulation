"""Test structures written as real CIF/POSCAR text."""

import warnings

from pymatgen.core import Lattice, Structure


def _quiet(fn):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return fn()


def silicon() -> Structure:
    return _quiet(
        lambda: Structure.from_spacegroup(
            "Fd-3m", Lattice.cubic(5.43), ["Si"], [[0, 0, 0]]
        )
    )


def rocksalt() -> Structure:
    return _quiet(
        lambda: Structure.from_spacegroup(
            "Fm-3m", Lattice.cubic(5.64), ["Na", "Cl"], [[0, 0, 0], [0.5, 0.5, 0.5]]
        )
    )


def iron() -> Structure:
    return Structure(Lattice.cubic(2.87), ["Fe", "Fe"], [[0, 0, 0], [0.5, 0.5, 0.5]])


def cif(structure: Structure) -> str:
    return _quiet(lambda: structure.to(fmt="cif"))


def poscar(structure: Structure) -> str:
    return _quiet(lambda: structure.to(fmt="poscar"))


DISORDERED_CIF = """data_disordered
_symmetry_space_group_name_H-M   'P 1'
_cell_length_a   4.0
_cell_length_b   4.0
_cell_length_c   4.0
_cell_angle_alpha   90
_cell_angle_beta   90
_cell_angle_gamma   90
_symmetry_Int_Tables_number   1
loop_
 _atom_site_type_symbol
 _atom_site_label
 _atom_site_fract_x
 _atom_site_fract_y
 _atom_site_fract_z
 _atom_site_occupancy
  Fe  Fe1  0.0  0.0  0.0  0.5
  Co  Co1  0.0  0.0  0.0  0.5
  O   O1   0.5  0.5  0.5  1.0
"""
