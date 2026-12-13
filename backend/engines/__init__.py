"""Execution engines: the back-ends that services hand work to (no Django imports).

One package per engine:

* ``workflow/``        the materials workflow engine: request -> stages -> atomate2/jobflow flow
                       (program adapters, custom workflows), job states -> calculation status,
                       raw outputs -> program-independent results
* ``jobflow_remote/``  runs jobflow flows on the SLURM cluster (a WorkflowEngine)
* ``jupyter/``         Python Lab: a Jupyter Server with IPython kernels on the backend host
* ``echo/``            in-memory example TaskEngine (tests and docs only)

Shared: :mod:`backend.engines.base` (the contracts) and :mod:`backend.engines.registry`.
See docs/project overview/adding-a-service.md.
"""
