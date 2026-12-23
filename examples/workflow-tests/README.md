# Workflow tests

Real calculations run through the whole platform (validation, plan, estimate, jobflow-remote, Slurm, status
sync, results) on the single-node test machine (8 vCPU, 5.7 GB RAM). The structure is 2-atom primitive Si,
the property is `static` (relax + SCF), the profile is `quick` and the method is PBE. Each folder holds the generated inputs, program
outputs, analyzed results and measured resource usage. Its README has a summary.

| Program | Calculation | Result | Notes |
|---|---|---|---|
| Quantum ESPRESSO 7.2 (source build) | [qe/static-calc-1f4a067c636d](qe/static-calc-1f4a067c636d/README.md) | completed | The first attempt found two bugs, both fixed: jobflow passes a `Structure` object rather than a dict, and the k-grids were 2π too coarse. The rerun completed. The Ubuntu 24.04 `quantum-espresso` package aborts on every input (`buffer overflow detected`), so QE was built from source. |
| ABINIT (Ubuntu package) | [abinit/static-calc-bc08e40160f0](abinit/static-calc-bc08e40160f0/README.md) | completed | |
| CP2K 2024.1 | [cp2k/static-calc-7c908ffafecd](cp2k/static-calc-7c908ffafecd/README.md) | failed: walltime | The relax (CELL_OPT, k-points) hit the 15 min default walltime while the machine was swapping. The measured job (2.0 core-hours, 2.1 GB) is recorded, so the next estimate is no longer the catalog default. |

Run the tests again (on a deployment, as an administrator):

```bash
.venv-backend/bin/python backend/manage.py run_workflow_tests --user admin                       # qe, abinit, cp2k
.venv-backend/bin/python backend/manage.py run_workflow_tests --user admin --programs vasp --properties all
.venv-backend/bin/python backend/manage.py run_workflow_tests --user admin --programs qe --cores 2      # 1 node, 2 cores (this run only)
MPP_REAL_WORKFLOW_USER=admin .venv-backend/bin/python -m pytest tests/real -v                   # same, as pytest
.venv-backend/bin/python scripts/dev/save_workflow_test.py calc-...                             # save a finished one
```
