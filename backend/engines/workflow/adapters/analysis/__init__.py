"""Program-independent analyses of the property engines (no program is started here).

Each program package (qe, cp2k, abinit, aims, lammps, vasp) runs its calculations and hands the numbers to
these modules, so every program produces the same fits and result documents. Engines depend on this package
and on :mod:`property_kit`, never on another program's package.
"""
