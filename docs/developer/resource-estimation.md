# Resource estimation from measured jobs

The platform does not predict CPU time or memory from theory. Every job measures what it actually
used. These measurements are stored, and the estimate for a new calculation (core-hours, memory,
Slurm walltime and credits) is fitted to them. Until a program and stage have measurements, the
catalog's default numbers are used, and the estimate says so.

```
 compute node (Slurm job)                       web backend                        planner
 ─────────────────────────                      ───────────                        ───────
 pre_run: MPP_JOB_START=$(date +%s)
 jf execute  (the job)
 post_run: usage_probe ── mpp_usage.json ──▶ sync() → resource_usage.collect ─▶ app_resource_usage
                                                                                    │
                     new request ──▶ adapter.estimate ──▶ estimation.predict ◀── resource_usage.predictor
                                                              (fitted models, cached 60 s)
```

## 1. Measuring: `backend/engines/workflow/usage_probe.py`

`post_run` of both workers in the jobflow-remote project (`deploy/jfremote/mp_prod.yaml`) runs:

```
python -m backend.engines.workflow.usage_probe || true
```

It uses only the standard library, so it runs in the worker environment. It writes
`mpp_usage.json` into the job's run directory and never makes the job fail.

| Field | Source |
|---|---|
| `elapsed_s` | now − `MPP_JOB_START` (set by `pre_run`); falls back to the Slurm start time |
| `cpu_s` | the Slurm job cgroup: cgroup v2 `cpu.stat` `usage_usec`, cgroup v1 `cpuacct.usage` |
| `peak_memory_mb` | cgroup v2 `memory.peak`, cgroup v1 `memory.max_usage_in_bytes` |
| `nodes`, `ntasks`, `cpus_per_node` | `SLURM_JOB_NUM_NODES`, `SLURM_NTASKS`, `SLURM_CPUS_ON_NODE` |
| `source` | `cgroup2`, `cgroup1` or `none` |

The cgroup is the job's own (`.../job_<id>/`), found from `/proc/self/cgroup`, so it covers every
MPI rank on the node. This needs Slurm's `proctrack/cgroup` and `task/cgroup`, which the setup
guides configure. Slurm accounting (`slurmdbd`) is **not** needed. On multi-node jobs the probe
runs on the first node: CPU time is scaled by the node count, and peak memory is per node.

## 2. Recording: `backend/apps/calculations/resource_usage.py`

`submission_service.sync` calls `collect(doc, jobs_by_stage)` on every status sync. For each job
in a finished state (`COMPLETED`, `FAILED`) it upserts one record into `app_resource_usage`:

- **key** `uuid:index@end_time`: a rerun of the same job is a new attempt, never an overwrite.
- **role**: `compute` (the job runs the program; its uuid is in `workflow.compute_jobs`, or its
  name matches a `workflow.dynamic_filters` filter) or `helper` (parsing, analysis).
- **test**: the calculation's `is_test`, true when a property was not validated yet (an
  administrator's validation run). Test runs are recorded and used like the others: they are
  real measurements on this cluster.
- **features**: copied from the stage's estimate (`estimate.stages[].features`) so the record
  describes the request that produced it.
- **requested**: nodes, cores and walltime from the estimate, and the estimate's basis.
- **measured**: elapsed, CPU time, peak memory, nodes, cores and source. Without
  `mpp_usage.json` (for example a job from before the probe), the jobflow start and end times are
  used and memory is unknown.
- **core_hours** = elapsed × allocated cores / 3600, and **cpu_efficiency** = CPU time /
  (elapsed × cores).

`read_usage_file` reads only inside the workers' work directories (`files_service.allowed_roots`).

The management command `python backend/manage.py record_resource_usage [--limit N]` (and the
"Collect" button on Admin > Resources) backfills records for calculations synced before the probe
existed.

## 3. Fitting: `backend/engines/workflow/estimation.py`

`stage_features(adapter, stage, request)` turns a request into features, using only the request:

| Feature | Rule |
|---|---|
| `sites` | atoms in the cell |
| `kpoints` | from the program's k-point parameter: `kspacing` (VASP KSPACING convention, 2π included), `kppa` / sites, `kpoint_density`, `k_density`; the `dos_` variant for DOS stages |
| `cutoff` | `ecutwfc`, `encut`, `ecut` or `cutoff`; for FHI-aims a basis size (light 1, intermediate 1.5, tight 2, really tight 3) |
| `spin` | `spin_polarized`, `ispin = 2`, `spin_mode = polarized`, `spin` |
| `calcs` | calculations in one job (`adapter.calculations_per_stage`: EOS points, displacements) |

The model is log-linear:

```
log y = b0 + b1·log(sites) + b2·log(kpoints) + b3·log(cutoff) + b4·spin + b5·log(calcs)
```

It is fitted separately for `y` = core-hours per job and `y` = peak memory per job, over the
`COMPLETED` compute records of one (program, stage). A method with at least
`MIN_SAMPLES_METHOD` (3) records gets a model of its own (`basis = "measured:method"`).

The fit is ridge regression on centred features, pulled towards `PRIOR`, the typical exponents
of plane-wave and Gaussian DFT (core-hours: sites 2, k-points 1, cutoff 1.5, spin ×1.8, calcs 1;
memory: sites 1.2, k-points 0.3, cutoff 1.5, spin ×1.4), with strength `RIDGE` = 2. The result:

- **one record**: the prior exponents, anchored at that measurement
- **a few records**: in between
- **many records**: the data decide the exponents

The residual spread σ (at least `MIN_SIGMA` = 0.25) gives an upper estimate, the median × exp(σ).
Leave-one-out median relative errors are shown on Admin > Resources (`model_error`).

## 4. Using it: `adapters/staged.py` `estimate()`

For each stage, the adapter computes the features and calls `estimation.predict`. The backend
installed the database predictor at start-up (`calculations/apps.py` → `resource_usage.install`).
Models are cached for 60 s per (program, stage, method).

| | Measured | No measurement yet |
|---|---|---|
| core-hours per job (credits) | median prediction | catalog `stage_cost` |
| walltime (Slurm `--time`) | upper estimate × `MEASURED_SAFETY` (1.25) / cores | catalog cost model |
| memory per job | upper estimate | not shown |
| `basis`, `samples` | `measured` / `measured:method`, N | `default`, 0 |

The estimate's notes say which stages were estimated from how many measured jobs. The Submit
page shows "Memory / job" and "Based on" columns, and Admin > Resources lists the models and the
latest records.

## 5. Walltime kills and retry

A job that hits its Slurm time limit is killed, and the program wrapper may then report an
unrelated error (custodian: "Validation failed: Cp2kOutputValidator"). The platform recognizes
these cases:

- `resource_usage.timed_out(calc)` is true when a failed job's measured elapsed time reached 95% of
  its requested walltime. `sync` then sets the outcome `walltime_exceeded`.
- custodian `ValidationError`s count as execution errors, not input errors, so they can be retried
  (`engines/workflow/status.py`).
- `submission_service.retry` doubles the time limit of such jobs, capped at
  `CLUSTER_MAX_WALLTIME_HOURS`, through `gateway.set_time_limit` (jobflow-remote
  `set_job_run_properties`) before rerunning them. The calculation's history records the change.

## 6. API

| Endpoint | Returns |
|---|---|
| `GET /api/v1/admin/resources/?limit=N` | per program/stage aggregates, fitted models with their errors, the latest N records |
| `POST /api/v1/admin/resources/collect/` | backfill (audited as `resources.collect`) |
| `GET /api/v1/calculations/{id}/resource-usage/` | Slurm accounting if available, and `measured`: the calculation's records |

## 7. Tests

`tests/backend/test_resource_estimation.py` covers:

- the probe on fake cgroup v1 and v2 trees
- the fit: the size exponent is learnt, one record anchors the prior
- the feature rules
- records from the usage file and from job times
- collect → predict → estimate
- the fallback to the catalog
- the walltime retry and the classifier
