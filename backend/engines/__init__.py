"""Execution engines: the back-ends that services hand work to (no Django imports).

One package per engine:

* ``workflow/``        the materials workflow engine: request -> stages -> atomate2/jobflow flow
                       (program adapters, custom workflows), job states -> calculation status,
                       raw outputs -> program-independent results
* ``jobflow_remote/``  runs jobflow flows on the SLURM cluster (a WorkflowEngine)
* ``python_kernel/``   Python Lab notebook kernels on the backend host (one process per notebook)
* ``echo/``            in-memory example TaskEngine (tests and docs only)

Shared: :mod:`backend.engines.base` (the contracts) and :mod:`backend.engines.registry`.
See docs/adding-a-service.md.
"""
