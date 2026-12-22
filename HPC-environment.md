# Environment Setup and Deployment Flow

This document describes the environment setup for the materials
first-principles calculation platform using atomate2, jobflow-remote,
VASP, SLURM, and MongoDB.

> The current installation is scripted: [docs/setup-single-node.md](docs/setup-single-node.md),
> [docs/setup-cluster.md](docs/setup-cluster.md) and [docs/programs-and-data.md](docs/programs-and-data.md).
> This document is the original design background; where its file names differ (for example
> `~/.jfremote/materials.yaml`), the generated `site/generated/` files apply.

## 1. Known environment

  Item                      Configuration
  ------------------------- ---------------------------
  HPC scheduler             SLURM
  Compute nodes             8
  CPU cores per node        16
  RAM per node              32 GB
  Total CPU cores           128
  Total RAM                 256 GB
  Python                    3.12
  Frontend                  Dash 4.0
  Workflow framework        atomate2 + jobflow
  Remote workflow manager   jobflow-remote
  Simulation engine         VASP
  Database                  MongoDB
  Large-object storage      MongoDB GridFS
  Runner location           Designated HPC login node
  Execution modes           One-node and multi-node

Some site-specific details are not yet known and must be supplied by the
HPC/database administrators: - HPC login hostname and whether it is a
stable, designated host - SLURM partition, account, QoS, wall-time and
memory policies - VASP module name, executable names, MPI
implementation, and license arrangements - Pseudopotential path and
permitted functional - Conda/Miniforge installation path - Shared
filesystem path and scratch retention policy - MongoDB hostname, port,
TLS CA, authentication database, and credentials - Whether persistent
Runner processes are permitted on the login node

## 2. Deployment topology

-   Web backend: runs on the application server.
-   MongoDB: runs on a private database server or approved private
    database service.
-   jobflow-remote Runner: runs on one designated HPC login node.
-   jobflow-remote worker: local worker on the login node, configured to
    submit to SLURM.
-   VASP: runs only inside SLURM allocations on compute nodes.

The backend and Runner communicate through MongoDB. The backend does not
need to SSH into the HPC login node for normal workflow submission.

## 3. Administrator checks before installation

Ask the HPC administrator to confirm:

1.  Persistent user processes and the jobflow-remote Runner are allowed
    on the designated login node.
2.  The login node can reach MongoDB over the approved private network
    and TLS port.
3.  SLURM commands such as `sbatch`, `squeue`, `sacct`, and `scancel`
    are available.
4.  The compute nodes can access the shared working directory using the
    same absolute path.
5.  The VASP module and MPI runtime are supported for SLURM execution.
6.  The intended CPU, memory, partition, account, QoS, and wall-time
    requests are permitted.
7.  The scratch filesystem's capacity, purge policy, and backup
    expectations are known.

If persistent services are prohibited on login nodes, use an approved
submit/management node instead. Do not bypass HPC policy with `nohup`,
`tmux`, or other process-detachment techniques.

## 4. Inspect the HPC environment

Connect to the designated login node:

``` bash
ssh HPC_USERNAME@HPC_LOGIN_HOST
```

Inspect the operating system and scheduler:

``` bash
hostname
uname -a
sinfo
sinfo -N -l
scontrol show partition
sbatch --version
squeue -u "$USER"
```

Inspect modules and VASP:

``` bash
module avail
module avail vasp
module avail openmpi
module avail intel

which vasp_std
which vasp_gam
```

The executable may not be found until the correct module is loaded:

``` bash
module purge
module load VASP_MODULE
which vasp_std
```

Replace placeholders with site-provided values.

## 5. Create directories

Example home-directory layout:

``` bash
mkdir -p ~/materials_platform/config
mkdir -p ~/materials_platform/logs
mkdir -p ~/materials_platform/scripts
mkdir -p ~/materials_platform/workflow_package
```

Example shared scratch layout:

``` bash
mkdir -p /scratch/$USER/materials_platform/single
mkdir -p /scratch/$USER/materials_platform/multi
mkdir -p /scratch/$USER/materials_platform/tmp
```

Confirm that the paths are shared between login and compute nodes. Do
not assume that a path named `/scratch` is shared or persistent; verify
with the HPC administrator.

Use a unique working directory per calculation. Do not share VASP
working directories between jobs.

## 6. Create the Python 3.12 environment

If the site provides Conda or Miniforge:

``` bash
module load PYTHON_OR_CONDA_MODULE

conda create -n materials_atomate2 python=3.12 -y
conda activate materials_atomate2

python --version
python -m pip install --upgrade pip setuptools wheel
```

If Conda is not available, use a supported Miniforge installation or a
Python virtual environment according to site policy.

Install the main packages:

``` bash
python -m pip install atomate2 jobflow-remote pymongo
```

Verify imports:

``` bash
python -c "import atomate2; print('atomate2 import OK')"
python -c "import jobflow; print('jobflow import OK')"
python -c "import jobflow_remote; print('jobflow-remote import OK')"
python -c "import pymongo; print('pymongo import OK')"
jf --help
```

Record the tested environment:

``` bash
python -m pip freeze > ~/materials_platform/requirements-lock.txt
```

Use the same compatible versions of custom workflow packages and
relevant jobflow/atomate2 dependencies on the backend and HPC
environment. Do not blindly upgrade production packages.

## 7. Configure VASP and MPI

Load the site-provided VASP module:

``` bash
module purge
module load VASP_MODULE

which vasp_std
```

Test that the VASP binary is compatible with the site's MPI and SLURM
integration. A representative VASP input set is required for a real
test.

For a simple one-node test, an illustrative SLURM script is:

``` bash
#!/bin/bash
#SBATCH --job-name=vasp_test
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=16
#SBATCH --cpus-per-task=1
#SBATCH --time=00:30:00
#SBATCH --output=vasp_%j.out
#SBATCH --error=vasp_%j.err

module purge
module load VASP_MODULE

export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1

srun vasp_std
```

Submit it from a directory containing valid VASP input files:

``` bash
sbatch vasp_test.sh
squeue -u "$USER"
```

After it finishes:

``` bash
sacct -j JOB_ID
```

Do not proceed until a basic VASP calculation works under SLURM.

### Pseudopotentials

Set the pseudopotential directory supplied by the site:

``` bash
export PMG_VASP_PSP_DIR=/SITE/PATH/TO/VASP/PSEUDOPOTENTIALS
```

A pymatgen configuration may be stored in `~/.pmgrc.yaml`:

``` yaml
PMG_VASP_PSP_DIR: /SITE/PATH/TO/VASP/PSEUDOPOTENTIALS
PMG_DEFAULT_FUNCTIONAL: PBE_54
```

Confirm that the functional and potential family are compatible with the
atomate2 workflow settings and the scientific protocol. Confirm license
and access requirements with the VASP administrator.

### Quantum ESPRESSO through QEpy (optional, next.md C5)

The QE jobs (`backend/engines/workflow/adapters/qe/jobs.py`) are Python functions that run
pw.x **in-process** through [QEpy](https://github.com/Quantum-MultiScale/QEpy). There is no
`pw.x` command line. QEpy is Quantum ESPRESSO compiled as a Python extension, so it is built
in the worker environment against the cluster's compiler and MPI:

``` bash
module load intel/2023.2                       # the compiler/MPI QEpy is built with (P11)
source /opt/mpplatform/worker-env/bin/activate
pip install mpi4py                             # MPI-parallel pw.x under srun
# Build QE as a shared library and QEpy on top of it, following QEpy's README for the
# matching QE version (QEpy pins a specific QE release).
python -c "import qepy, qepy.driver, qepy.calculator; print(qepy.__file__)"
```

Pseudopotentials: `scripts/setup/prepare_data.py --qe` downloads SSSP 1.3.0 into the data folder,
one folder per family (`--qe-extra` adds the PseudoDojo UPF families):

```
<MPP_DATA>/qe/SSSP_efficiency/Si.pbe-n-rrkjus_psl.1.0.0.UPF ...
<MPP_DATA>/qe/SSSP_precision/...
```

A file is used for an element when its name starts with the symbol followed by `.`, `_` or
`-` (case-insensitive). The generated `mpp-env.sh` sets `QE_PSEUDO_DIR` to `<MPP_DATA>/qe` and puts
the platform checkout on `PYTHONPATH`, because the workers import the QE jobs from it
(`backend.engines.workflow` does not need Django). `QE_BIN` in `site/site.conf` sets `QE_BIN_DIR`
for the QE jobs ([docs/programs-and-data.md](docs/programs-and-data.md)).

**Property engines.** Projected DOS, charge density, optics, infrared/Raman and the work function also need QE's post-processing programs (projwfc.x, pp.x, epsilon.x, ph.x, dynmat.x) from the same QE build (`QE_BIN_DIR`). Some properties need optional pseudopotential families or Python packages (phono3py, BoltzTraP2). See [docs/modeling program/qe-properties.md](docs/modeling%20program/qe-properties.md).

**Smoke test before enabling QE for users.** The QEpy calls are isolated in
`adapters/qe/qepy_runner.py`. The platform's tests replace that module, so it must be checked
here, on a compute node, inside an allocation:

``` bash
srun -N1 -n4 python - <<'EOF'
from pathlib import Path
from pymatgen.core import Structure, Lattice
from backend.engines.workflow.adapters.qe import inputs, jobs
s = Structure.from_spacegroup("Fd-3m", Lattice.cubic(5.43), ["Si"], [[0, 0, 0]]).as_dict()
settings = inputs.qe_settings({"ecutwfc": 30, "kspacing": 0.4}, {"pseudo_family": "SSSP_efficiency"})
doc = jobs.qe_scf.original(s, settings)
print(doc["output"]["energy"], doc["output"]["efermi"])
EOF
```

Then submit a Si "band structure + DOS" calculation with the Quick profile from the platform
and check that its Results tab shows the bands and DOS. If QEpy's `Driver`/`QEpyCalculator`
keyword names differ in your QEpy version, only `qepy_runner.py` needs adapting.

## 8. Configure atomate2

Create:

`~/materials_platform/config/atomate2.yaml`

Example starting configuration:

``` yaml
VASP_CMD: srun vasp_std
VASP_GAMMA_CMD: srun vasp_gam
VASP_NCL_CMD: srun vasp_ncl

VASP_HANDLE_UNSUCCESSFUL: error
VASP_CUSTODIAN_MAX_ERRORS: 5

VASP_STORE_VOLUMETRIC_DATA:
  - CHGCAR
```

The exact accepted keys and values must be checked against the installed
atomate2 version. Store only the additional VASP files that the platform
needs; large files can rapidly consume MongoDB/GridFS storage.

Set the configuration path in the environment used by the worker:

``` bash
export ATOMATE2_CONFIG_FILE="$HOME/materials_platform/config/atomate2.yaml"
```

Ensure the SLURM job environment inherits or explicitly sets the
required configuration and pseudopotential variables.

## 9. Configure MongoDB connectivity

The web backend and HPC login node both need private network access to
MongoDB.

Recommended security: - Private hostname and network route - TLS
enabled - Authentication enabled - Separate least-privilege accounts for
backend and HPC - Credentials stored in a protected secrets mechanism -
Firewall rules that allow only required application and HPC hosts

Test network access from the login node:

``` bash
nc -vz MONGODB_HOST 27017
```

Install the driver if necessary:

``` bash
python -m pip install pymongo
```

Test a connection (use a secret URI supplied securely; do not commit
it):

``` python
from pymongo import MongoClient

client = MongoClient(
    MONGODB_URI,
    serverSelectionTimeoutMS=5000,
)

print(client.admin.command("ping"))
```

A successful test returns an `ok: 1.0` response.

Use the same MongoDB deployment for: - jobflow-remote queue and workflow
state - jobflow output documents - atomate2 task/output documents as
configured - GridFS large objects - platform application collections

Keep application collections separate from workflow collections.
Configure queue and JobStore through the configuration generated by the
installed jobflow-remote release. Do not assume collection names or YAML
field names from an example are valid for every release.

GridFS is MongoDB's large-object storage mechanism. A bucket named
`outputs_blobs`, for example, uses `outputs_blobs.files` and
`outputs_blobs.chunks`.

## 10. Generate and configure the jobflow-remote project

Activate the environment:

``` bash
conda activate materials_atomate2
```

Generate a project using the installed CLI:

``` bash
jf project generate materials
```

Inspect the generated file:

``` text
~/.jfremote/materials.yaml
```

Use the generated configuration template and the documentation for the
installed jobflow-remote version as the source of truth.

### Worker design

Because the Runner is on the login node, configure local workers that
submit to SLURM. Do not configure SSH/remote workers to connect back to
the same login node unless there is a specific reason and the installed
release requires it.

Create two logical worker profiles:

**`vasp_single`** - Local worker - SLURM scheduler - One node - 16 tasks
per node - One CPU per task - Example memory request: about 28 GB per node (below the
node's usable RealMemory from `scontrol show node`) -
Example wall time: 4 hours - Multiple independent jobs allowed, subject
to SLURM limits

**`vasp_multi`** - Local worker - SLURM scheduler - Eight nodes - 16
tasks per node - One CPU per task - Example memory request: about 28 GB per
node (below the usable RealMemory) - Example wall time: 24 hours - One large job at a time as an
initial operational policy

The worker's exact resource keys, `max_jobs` behavior, `pre_run`
semantics, and scheduler options are version-dependent. Use the
generated configuration and current versioned documentation to create
the final YAML. Do not copy unsupported keys from an illustrative
configuration.

Protect the project configuration:

``` bash
chmod 600 ~/.jfremote/materials.yaml
```

Keep MongoDB credentials out of Git. Prefer an approved secret manager
or protected environment/configuration mechanism.

### Check the project

``` bash
jf project check --errors
```

Resolve all reported errors before starting the Runner.

If the installed version requires an initialization command for a new
queue database, follow its documentation. Never run a destructive reset
command against an existing production database.

## 11. Start the Runner on the designated login node

Obtain administrator approval for the persistent service first.

Start a single Runner using the command supported by the installed
release:

``` bash
jf runner start --single
```

Inspect its state using the CLI help and commands for the installed
version:

``` bash
jf runner --help
jf runner info
```

Stop it using the documented command:

``` bash
jf runner stop
```

A single designated Runner host is the recommended initial topology. Do
not start duplicate unmanaged Runner instances.

The Runner should be supervised using the mechanism approved by the HPC
site. Do not assume `systemd --user`, Supervisor, `tmux`, or detached
shell processes are permitted. Plan for a controlled restart after
login-node maintenance or reboot.

## 12. Configure resource profiles

Illustrative one-node profile:

``` python
single_resources = {
    "nodes": 1,
    "ntasks_per_node": 16,
    "cpus_per_task": 1,
    "mem": "28G",
    "partition": "SITE_PARTITION",
    "time": "04:00:00",
}
```

Illustrative eight-node profile:

``` python
multi_resources = {
    "nodes": 8,
    "ntasks_per_node": 16,
    "cpus_per_task": 1,
    "mem": "28G",
    "partition": "SITE_PARTITION",
    "time": "24:00:00",
}
```

These are starting examples, not guaranteed universal jobflow-remote
resource dictionaries. Confirm the installed scheduler adapter's schema
and generated SLURM script. Some systems interpret memory as per-node
and others expose different resource fields.

Check generated job scripts before submitting production VASP jobs.
Verify that the allocation has the expected node count, task count,
memory, partition, and wall time.

## 13. Test jobflow-remote without VASP

First test the queue, Runner, local worker, SLURM submission, and result
retrieval using a simple jobflow example supported by the installed
release.

The example job and submission API can change between releases. Use the
installed jobflow-remote examples and CLI documentation rather than
assuming an import path from an older tutorial.

After submission: - Confirm that a queue record is created. - Confirm
that the Runner claims the work. - Confirm that SLURM receives a job. -
Confirm that the job runs and finishes. - Confirm that the workflow
result is returned and stored. - Confirm that the backend can read the
result.

## 14. Test VASP through atomate2

After the infrastructure-only workflow passes:

1.  Build a small test structure.
2.  Create an atomate2 relaxation job with the installed release.
3.  Submit it to `vasp_single`.
4.  Confirm the generated SLURM allocation.
5.  Confirm VASP starts with the correct executable and MPI task count.
6.  Confirm the calculation completes.
7.  Confirm atomate2 parses the output.
8.  Confirm the jobflow output is stored in MongoDB.
9.  Confirm any configured GridFS objects can be read back.

Only after this succeeds should the eight-node test be attempted.

## 15. Test eight-node VASP execution

Submit a representative calculation to `vasp_multi`.

Verify the allocation:

``` bash
scontrol show job JOB_ID
```

Check node and task allocation:

``` bash
sacct -j JOB_ID --format=JobID,JobName,State,NodeList,AllocCPUS,Elapsed,MaxRSS
```

Confirm that: - Eight nodes were allocated. - There are 16 MPI tasks per
node (128 total). - The correct VASP executable is used. - The MPI
runtime works across nodes. - The shared working directory is visible. -
Results return to MongoDB successfully.

Benchmark performance. A multi-node allocation should be used only when
it improves throughput or is necessary for memory/performance
requirements.

## 16. Backend integration

Install compatible jobflow-remote and workflow-package versions on the
backend server. Configure the same project identity, worker names, and
MongoDB queue/jobstore connection as required by the installed release.

The backend submission service should: 1. Validate user inputs. 2.
Create an application calculation record. 3. Build an atomate2 job or
flow. 4. Select `vasp_single` or `vasp_multi`. 5. Submit the flow
through the supported jobflow-remote API. 6. Save returned flow/job
identifiers in the application record. 7. Return an application
calculation ID to Dash.

The backend should not execute VASP or issue SLURM commands.

Keep custom workflow functions in a versioned, installable Python
package available to the backend and HPC execution environment. Ensure
remote jobs can import those functions.

## 17. Monitoring and recovery

Monitor: - Backend API health - MongoDB connection and storage - Runner
process and heartbeat - SLURM pending/running/completed/failed states -
Scratch filesystem capacity - GridFS/database growth - Calculation
failures and output-transfer failures

If the Runner stops, SLURM jobs may continue. On restart, reconcile
actual scheduler state and jobflow-remote state. Do not blindly resubmit
jobs that may still be running.

Do not mark a calculation as fully available to the user merely because
the VASP process ended. Output parsing, transfer, and persistence may
still be pending.

Back up MongoDB consistently, including GridFS `files` and `chunks`
collections. Define retention and cleanup policies for scratch data and
large VASP artifacts.

## 18. Deployment checklist

-   [ ] Administrator approves persistent Runner on the login node.
-   [ ] Designated login node and hostname are confirmed.
-   [ ] SLURM partition/account/QoS limits are confirmed.
-   [ ] VASP and MPI modules are confirmed.
-   [ ] VASP test calculation succeeds under SLURM.
-   [ ] Shared filesystem path is confirmed on login and compute nodes.
-   [ ] Python 3.12 environment is created.
-   [ ] atomate2 and jobflow-remote are installed and version-pinned.
-   [ ] MongoDB network access and TLS are tested from backend and login
    node.
-   [ ] Separate least-privilege MongoDB accounts are created.
-   [ ] atomate2 and pymatgen configuration is validated.
-   [ ] jobflow-remote project is generated.
-   [ ] Local SLURM worker configuration passes
    `jf project check --errors`.
-   [ ] Runner starts and remains active under site policy.
-   [ ] Simple non-VASP workflow completes.
-   [ ] One-node VASP relaxation completes.
-   [ ] Eight-node VASP calculation completes.
-   [ ] MongoDB documents and GridFS objects are verified.
-   [ ] Backend submits and monitors a calculation.
-   [ ] Runner restart and interrupted-job recovery are tested.
-   [ ] MongoDB backup and scratch-retention policies are documented.

## 19. Final implementation order

Recommended sequence:

1.  Confirm HPC administrator policies and site-specific values.
2.  Verify VASP and SLURM independently.
3.  Verify shared filesystem.
4.  Create the Python environment.
5.  Install atomate2 and jobflow-remote.
6.  Configure and test MongoDB connectivity.
7.  Configure pymatgen and atomate2.
8.  Generate the jobflow-remote project.
9.  Configure local SLURM workers using the installed version's schema.
10. Validate with `jf project check --errors`.
11. Obtain approval and start the login-node Runner.
12. Run a simple non-VASP workflow.
13. Run a one-node VASP test.
14. Run an eight-node VASP test.
15. Connect the backend submission and monitoring services.
16. Add production monitoring, quotas, backups, and recovery procedures.

## 20. Version and configuration caution

atomate2, jobflow, and jobflow-remote configuration formats and APIs can
change. Treat commands and code examples in this document as a
deployment flow, not as a guarantee that every YAML key or Python import
works unchanged across all releases.

Before production: - Record exact package versions. - Use the generated
jobflow-remote project configuration. - Consult documentation matching
those versions. - Validate worker, scheduler, resource, queue, and
JobStore settings. - Inspect generated SLURM scripts. - Test end-to-end
with a small calculation.

Do not initialize or reset a queue in a way that deletes existing
production data.
