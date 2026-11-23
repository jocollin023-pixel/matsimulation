"""Integrations with externally managed systems. Framework-independent (no Django).

* ``mongodb/``          client, logical collection names (``app_*``), index definitions
* ``jobflow_remote/``   the gateway: submit flows, read job states and outputs, cancel, retry.
                        The only module that talks to jobflow-remote.
* ``slurm_monitoring/`` read-only squeue/sinfo/sacct/sreport: fixed argument lists,
                        parsers, and a short MongoDB cache. Never sbatch or scancel.
"""
