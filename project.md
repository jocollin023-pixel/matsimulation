# Materials First-Principles Calculation Automation Platform

## 1. Project overview

Build a web-based platform for automated first-principles calculations
of materials, molecules, and battery-related systems using **VASP**,
**atomate2**, and **jobflow**. The platform consists of a Dash frontend,
a Python backend, a workflow-management layer, an HPC execution
environment, and MongoDB-based persistence.

The platform should let users submit calculations, monitor their
progress, inspect results, and access selected calculation artifacts
without interacting directly with the HPC scheduler.

### Core technology choices

  Layer                              Technology
  ---------------------------------- ----------------------------------------------
  Frontend                           Python 3.12, Dash 4.0
  Backend                            Python 3.12, application API/services
  Workflow definitions               atomate2 and jobflow
  Remote/HPC orchestration           jobflow-remote
  Scheduler                          SLURM
  Simulation engine                  VASP
  Primary database                   MongoDB
  Large calculation-object storage   MongoDB GridFS
  HPC resources                      8 nodes, 16 CPU cores and 32 GB RAM per node

**Storage decision:** use MongoDB as the database and storage platform.
GridFS is a storage facility provided by MongoDB itself, not a separate
database product. Do not introduce a separate object-storage system as a
required part of this design unless a future operational requirement
justifies it.

## 2. Functional scope

The platform is intended to support explorers and calculation workflows
for:

-   Materials
-   Molecules
-   Batteries

The calculation automation layer should be extensible. New calculation
types should be added as workflow modules rather than embedded directly
in frontend callbacks.

Potential calculation capabilities include:

-   Structure relaxation
-   Static total-energy calculations
-   Density of states (DOS)
-   Electronic band structures
-   Elastic properties
-   Phonons
-   Equation of state
-   Magnetic calculations
-   Battery-related structure and property workflows

The exact workflows and supported properties should be validated against
the installed atomate2 release, VASP version, pseudopotential setup, and
the scientific requirements of the platform.

## 3. High-level architecture

``` text
User browser
    |
    | HTTPS
    v
Web application server
    |
    +-- Dash 4.0 frontend
    |
    +-- Python backend / API
            |
            | application requests and results
            v
        MongoDB
            ^
            | queue, workflow state, output documents,
            | GridFS objects
            |
HPC login node
    |
    +-- jobflow-remote Runner
    |
    +-- local jobflow-remote worker(s)
            |
            | sbatch / squeue / scancel
            v
        SLURM scheduler
            |
            +-- Compute node 1: 16 cores, 32 GB RAM
            +-- Compute node 2: 16 cores, 32 GB RAM
            +-- Compute node 3: 16 cores, 32 GB RAM
            +-- Compute node 4: 16 cores, 32 GB RAM
            +-- Compute node 5: 16 cores, 32 GB RAM
            +-- Compute node 6: 16 cores, 32 GB RAM
            +-- Compute node 7: 16 cores, 32 GB RAM
            +-- Compute node 8: 16 cores, 32 GB RAM
                    |
                    v
                  VASP
```

### Component responsibilities

**Dash frontend** - Provides material, molecule, and battery
explorers. - Collects calculation inputs and resource preferences. -
Displays workflow status and calculation results. - Does not execute
VASP or issue SLURM commands.

**Backend** - Authenticates users and validates requests. - Creates
application-level calculation records. - Selects the appropriate
workflow and resource profile. - Submits workflows through
jobflow-remote. - Associates jobflow-remote job/flow identifiers with
application calculation IDs. - Exposes status and result APIs to Dash. -
Enforces per-user quotas and authorization.

**atomate2** - Supplies reusable VASP calculation makers and
workflows. - Prepares inputs and parses outputs. - Uses pymatgen and
related materials-science libraries.

**jobflow** - Represents calculations as jobs and workflows. - Tracks
dependencies and workflow outputs.

**jobflow-remote** - Provides the remote queue, worker, scheduler
integration, monitoring, and result-transfer workflow. - Connects
submitted workflows to SLURM execution.

**SLURM** - Allocates compute nodes, CPU tasks, memory, wall time, and
partitions. - Controls when calculations run. - Enforces site and
account policies.

**VASP** - Executes the first-principles calculations on allocated
compute nodes.

**MongoDB** - Stores application records, jobflow/jobflow-remote
records, task documents, calculation outputs, and GridFS data. -
Provides the shared persistence layer between the web backend and HPC
workflow system.

## 4. HPC hardware and execution model

The cluster has:

  Resource      Per node   Cluster total
  ----------- ---------- ---------------
  Nodes                1               8
  CPU cores           16             128
  RAM              32 GB          256 GB

The cluster uses SLURM.

Two execution modes are required.

### 4.1 Single-node calculations

A standard calculation requests one node and up to 16 MPI tasks.

Illustrative resource profile:

``` yaml
nodes: 1
ntasks_per_node: 16
cpus_per_task: 1
mem: 28G
time: "04:00:00"
```

The memory request is an example that leaves headroom on a 32 GB node (usable RealMemory is
lower than the installed RAM; check `scontrol show node`).
The actual request must follow the cluster's memory accounting and
partition policy.

This mode is suitable for many independent relaxation, static, DOS, and
other calculations, depending on their computational requirements.

### 4.2 Multi-node calculations

A large calculation can request all eight nodes.

Illustrative resource profile:

``` yaml
nodes: 8
ntasks_per_node: 16
cpus_per_task: 1
mem: "28G"
time: "24:00:00"
```

This corresponds to 128 MPI tasks and a per-node memory request. Do not
assume that every VASP calculation benefits from eight nodes; benchmark
scaling for representative systems.

### 4.3 Concurrent calculations

The preferred throughput model is to run multiple independent one-node
calculations concurrently when possible. Large multi-node jobs can be
submitted as needed and queued by SLURM until resources become
available.

The scheduler, not the web application, decides which nodes are
allocated. Worker submission limits are not a substitute for SLURM
account, partition, QoS, or fair-share limits.

## 5. Runner placement and HPC execution architecture

**Selected deployment decision:** run the jobflow-remote Runner on a
designated HPC login node.

Because the Runner is on the same host that invokes the scheduler
commands, configure the relevant jobflow-remote workers as local workers
(subject to the installed jobflow-remote version's configuration
schema). The local worker submits jobs to SLURM; VASP itself runs on
allocated compute nodes.

The intended flow is:

1.  The backend submits a workflow to the MongoDB-backed jobflow-remote
    queue.
2.  The Runner on the designated login node reads pending work.
3.  The local worker prepares the execution and submits it to SLURM.
4.  SLURM allocates one or more compute nodes.
5.  VASP runs on the compute nodes.
6.  The worker/Runner monitors execution and handles result retrieval.
7.  Jobflow/jobflow-remote records and calculation outputs are updated
    in MongoDB.
8.  The backend retrieves application-relevant state and results for
    Dash.

### Login-node policy dependency

Persistent processes may be prohibited or restricted on HPC login nodes.
Before production deployment, obtain explicit administrator approval
for: - A persistent jobflow-remote Runner. - Its process
supervisor/daemon. - Regular scheduler status queries. - Network access
to MongoDB. - The expected CPU, memory, and filesystem activity.

If the cluster prohibits persistent services on login nodes, move the
Runner to an approved submit/management node. Do not attempt to bypass
cluster process policies with `nohup`, `tmux`, or another mechanism.

## 6. Network architecture

  -----------------------------------------------------------------------
  Source                  Destination             Purpose
  ----------------------- ----------------------- -----------------------
  User browser            Web server              HTTPS

  Web backend             MongoDB                 Application records,
                                                  queue submission,
                                                  results

  HPC login node          MongoDB                 Runner queue, jobstore,
                                                  workflow state

  HPC login node          SLURM control services  Submit and monitor jobs

  Compute nodes           Shared HPC filesystem   Read inputs and write
                                                  outputs

  Compute nodes           MongoDB                 Only if the actual
                                                  execution code requires
                                                  direct database access
  -----------------------------------------------------------------------

The backend does not need SSH access to the HPC login node in this
architecture. The shared MongoDB queue is the integration point.

MongoDB must not be exposed to the public internet. Use private
networking, authentication, TLS, firewall allowlists, and separate
least-privilege database users for the backend and HPC system.

## 7. MongoDB data design

Use one MongoDB deployment. Keep application data logically separate
from jobflow/jobflow-remote and atomate2 collections.

Suggested logical areas:

### Application collections

-   `users`
-   `calculation_requests`
-   `platform_projects`
-   `user_preferences` (if required)

### Workflow and calculation collections

Use the collection names and schema expected by the installed
jobflow-remote and jobflow versions. Example names may include: - job
queue collection - flow collection - auxiliary queue collection - batch
collection - jobstore output collection

Do not assume that collection names or configuration keys in an example
are universal. Generate and validate the project configuration using the
installed jobflow-remote version and its documentation.

### GridFS

Use a dedicated GridFS bucket for large calculation objects where
supported by the configured jobstore, for example `outputs_blobs`.
GridFS uses two collections: - `outputs_blobs.files` -
`outputs_blobs.chunks`

GridFS is part of MongoDB. Do not manually create or modify its internal
collections.

### Data retention

Not every VASP output needs to be retained indefinitely. Define a policy
for: - Small structured results (energies, structures, forces,
metadata) - DOS and band-structure objects - Volumetric data such as
CHGCAR - Large restart files such as WAVECAR - Raw output files such as
OUTCAR and vasprun.xml

Retain only the artifacts required by scientific reproducibility, user
access, and operational policy. Verify successful transfer and storage
before scratch cleanup.

Back up the jobflow collections and both GridFS collections
consistently.

## 8. Backend-to-workflow integration

The backend should expose application-level operations such as:

-   Create calculation request
-   Validate calculation inputs
-   Select workflow
-   Select resource profile
-   Submit workflow
-   Get calculation status
-   Get calculation results
-   Cancel calculation (subject to jobflow-remote and SLURM support)
-   Retry or create a new workflow after failure

The backend should maintain its own application record, for example:

``` json
{
  "calculation_id": "application-generated-id",
  "user_id": "application-user-id",
  "workflow_type": "structural_relaxation",
  "material_id": "material-identifier",
  "worker": "vasp_single",
  "resource_profile": "single_node",
  "jobflow_project": "materials",
  "job_ids": [],
  "status": "SUBMITTED",
  "created_at": "UTC timestamp"
}
```

This is an application-level example, not a jobflow-remote database
schema.

Do not make the frontend depend directly on internal jobflow-remote
MongoDB document structures. Use a backend service layer to translate
workflow states into stable application statuses.

Suggested application statuses:

``` text
CREATED
VALIDATING
SUBMITTED
QUEUED
RUNNING
COMPLETED
FAILED
CANCELLED
```

A SLURM job finishing does not necessarily mean all output transfer and
post-processing has finished. Keep computation state and
result-availability state distinguishable.

## 9. Suggested source-code organization

``` text
materials_platform/
|
|-- frontend/
|   |-- app.py
|   |-- pages/
|   |-- components/
|   `-- assets/
|
|-- backend/
|   |-- api/
|   |-- authentication/
|   |-- calculation_manager/
|   |-- workflow_manager/
|   |-- database/
|   `-- schemas/
|
|-- workflow_package/
|   |-- makers/
|   |-- jobs/
|   |-- flows/
|   `-- config/
|
|-- deployment/
|   |-- environment/
|   |-- mongodb/
|   |-- hpc/
|   `-- monitoring/
|
`-- documentation/
    |-- project.md
    `-- environment.md
```

Put custom jobflow jobs, makers, and workflow functions in an
installable Python package. They must be importable in the environment
where the Runner/worker executes the workflow. Keep compatible package
versions across backend and HPC environments.

## 10. Production reliability and security requirements

-   Use a designated, stable login/submit host.
-   Obtain approval for a persistent Runner on that host.
-   Use a dedicated Python environment and pinned dependencies.
-   Use private MongoDB networking, TLS, and least-privilege users.
-   Store secrets outside source control and protect configuration
    files.
-   Use unique working directories per job.
-   Use a shared filesystem path visible to login and compute nodes.
-   Confirm scratch retention and capacity.
-   Enforce per-user and per-project resource quotas.
-   Monitor Runner health, MongoDB health, SLURM states, and storage
    usage.
-   Reconcile SLURM state after Runner interruptions; do not blindly
    resubmit jobs.
-   Back up MongoDB and GridFS consistently.
-   Retain failed-job logs for debugging.
-   Test one-node and multi-node execution before enabling general user
    submissions.

## 11. Acceptance criteria

The deployment is ready for initial production use when:

1.  The backend can connect to MongoDB securely.
2.  The HPC login node can connect to MongoDB securely.
3.  The Runner can remain active under HPC policy.
4.  The local worker can submit a simple job to SLURM.
5.  A simple jobflow workflow completes and its result is retrieved.
6.  A one-node VASP calculation completes.
7.  An eight-node VASP calculation completes.
8.  Results and selected large objects are stored and can be read back
    from MongoDB/GridFS.
9.  The backend can associate workflow identifiers with application
    calculation records.
10. Runner restart and interrupted-job recovery have been tested.

## 12. Important implementation note

Configuration examples must be checked against the exact installed
versions of atomate2, jobflow, jobflow-remote, pymatgen, custodian,
MongoDB drivers, and the site's SLURM integration. Use
`jf project generate`, the generated configuration template,
`jf project check --errors`, and the matching versioned documentation as
the source of truth. Do not copy unverified YAML keys or assume that a
resource dictionary has identical meaning across jobflow-remote
releases.
