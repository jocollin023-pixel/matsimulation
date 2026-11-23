"""Workflow engine: turns a validated request into an atomate2 workflow and its results
into plot-ready data. Framework-independent (no Django imports).

* ``structures.py``  parse and validate uploaded CIF/POSCAR files, content hash
* ``parameters.py``  schema-driven parameter validation and defaults
* ``planner.py``     request -> DAG of stages, shared stages kept once, stage fingerprints
* ``dag.py``         ordering, cycle detection, layout for drawing
* ``adapters/``      one adapter per program (VASP, CP2K, ABINIT, FHI-aims, force fields):
                     stages, checks, estimates, atomate2 flow builder; ``registry.py``
                     maps catalog programs to adapters
* ``status.py``      jobflow-remote job states -> stage states -> calculation status
* ``results/``       atomate2 outputs -> program-independent results

Executable workflow code lives here in version-controlled modules, never in the
database (webapp.md 5.5).
"""
