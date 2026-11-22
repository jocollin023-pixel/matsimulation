# Automated First-Principles Materials Modeling Platform

## Full Project Description and Technical Specification

**Purpose:** Product and engineering specification for Claude AI\
**Primary deployment:** Linux HPC cluster managed by SLURM\
**Application stack:** Python 3.12, Dash 4.0, Django, Django REST
Framework, atomate2, jobflow, VASP/CP2K and other configurable modeling
engines\
**Database policy:** MongoDB is the only database. MongoDB GridFS is the
persistent file store.

------------------------------------------------------------------------

# 1. Project Overview

Build a web-based platform that allows researchers to submit, monitor,
analyze, and manage automated first-principles materials-property
calculations on a Linux high-performance computing (HPC) cluster.

Users should be able to:

1.  Upload a crystal structure or select a material from an integrated
    materials database.
2.  Preview and inspect the structure interactively.
3.  Select a computational modeling program, such as VASP or CP2K.
4.  See only the calculation properties supported by the selected
    program and enabled HPC configuration.
5.  Select one or more properties and calculation methods.
6.  Choose a standard input profile or configure calculation parameters
    manually.
7.  Review a generated calculation plan, resource estimate, and credit
    estimate.
8.  Submit the calculation.
9.  Monitor workflow and SLURM job status.
10. Explore scientific results and download authorized calculation
    files.
11. Manage subscriptions, credits, and calculation history.

The platform must automate the construction and execution of multi-stage
workflows. It should use atomate2 and jobflow wherever supported, while
allowing program-specific adapters and validated custom workflows for
engines that do not have a suitable atomate2 integration.

The design must be modular, extensible, reproducible, secure, and
suitable for production deployment.

## 1.1 Core architecture principles

-   MongoDB is the only database used by the application.
-   MongoDB GridFS stores all persistent uploaded, input, output, and
    artifact files.
-   Do not introduce PostgreSQL, SQLite, Redis, or another database as a
    required dependency.
-   Use PyMongo-backed repositories/services for application
    persistence. Do not assume Django's standard ORM natively supports
    MongoDB.
-   Django REST Framework remains the HTTP API layer.
-   Dash is the user-facing frontend.
-   atomate2/jobflow is the workflow automation layer where supported.
-   VASP, CP2K, and other configured computational programs perform the
    scientific calculations.
-   SLURM schedules calculations on HPC compute nodes.
-   Do not execute production scientific calculations on the login/head
    node.
-   Temporary working directories on cluster storage are permitted
    because scientific programs require filesystem access. Persistent
    files must be copied into GridFS.
-   The frontend must never hardcode program capabilities, calculation
    properties, methods, or parameter schemas. These are loaded from
    backend APIs.
-   A capability must not be advertised as available until its complete
    execution and result-extraction path has been validated.

------------------------------------------------------------------------

# 2. HPC Environment and Deployment Assumptions

The initial deployment environment is:

  Item                       Configuration
  -------------------------- --------------------------------
  Scheduler                  SLURM
  Cluster size               8 Linux nodes
  CPU cores per node         16
  RAM per node               64 GB
  Primary application host   Login/head node
  Scientific execution       SLURM compute nodes only
  Database                   MongoDB only
  Persistent file storage    MongoDB GridFS
  Workflow framework         atomate2 + jobflow
  Python                     3.12
  Frontend                   Dash 4.0
  Backend                    Django + Django REST Framework

Treat these values as initial configuration, not hardcoded assumptions.
The system must support changes to node count, memory, CPU count,
partitions, queues, walltime, executable paths, and software versions
through administrator-managed configuration.

## 2.1 Login/head node responsibilities

The login/head node may host:

-   Dash frontend service.
-   Django REST API service.
-   Authentication and authorization services.
-   MongoDB client connections.
-   Workflow submission and coordination services.
-   Persistent workflow/queue workers, if configured for the site.
-   SLURM monitoring and reconciliation services.
-   Administrative services.
-   Logs and metrics.

The login node must not run VASP, CP2K, or other production
computational workloads directly. It may prepare input data and submit
jobs to SLURM.

## 2.2 Compute node responsibilities

Compute nodes execute scientific programs through SLURM allocations.

The execution process must:

1.  Receive a validated job/workflow specification.
2.  Prepare a temporary working directory on configured cluster storage.
3.  Retrieve required input structures and files from GridFS.
4.  Generate program-specific input files.
5.  Load configured software modules or environments.
6.  Execute the scientific program under SLURM.
7.  Capture logs, exit codes, resource usage, and output files.
8.  Upload persistent output files and artifacts to GridFS.
9.  Persist normalized results and execution metadata in MongoDB.
10. Report completion or failure to the workflow manager.

Shared filesystem access is preferred when available, but the
implementation must not assume all nodes share a filesystem. The
administrator must configure the working-directory and transfer
strategy.

------------------------------------------------------------------------

# 3. Technology Stack

## 3.1 Frontend

-   Python 3.12
-   Dash 4.0
-   Plotly
-   Crystal Toolkit for crystal structure visualization
-   Dash Bootstrap Components or another consistent component library,
    if desired
-   REST API client layer
-   Secure authentication/session integration with the backend

## 3.2 Backend

-   Python 3.12
-   Django
-   Django REST Framework
-   PyMongo
-   MongoDB GridFS
-   atomate2
-   jobflow
-   pymatgen
-   monty
-   program-specific Python packages and parsers
-   SLURM command-line tools and/or a carefully validated SLURM
    integration

## 3.3 Scientific programs

The initial program candidates are:

-   VASP
-   CP2K

The architecture should permit later integration of:

-   ABINIT
-   FHI-aims
-   Q-Chem
-   Additional atomate2-supported engines
-   Interatomic potentials and force-field engines, clearly separated
    from first-principles electronic-structure programs

Only programs installed, licensed where applicable, configured, and
validated on the HPC cluster may be enabled for production.

## 3.4 Infrastructure

-   Linux
-   SLURM
-   MongoDB
-   MongoDB GridFS
-   systemd for service management where appropriate
-   environment modules or configured software environments
-   centralized configuration and secrets management
-   backup and restore procedures for MongoDB

------------------------------------------------------------------------

# 4. MongoDB-Only Data Architecture

MongoDB is the sole database technology for the entire platform,
including application data, workflow metadata, calculation records,
results metadata, credit ledgers, and persistent file storage.

Do not add PostgreSQL, SQLite, Redis, or another database/broker as a
required dependency.

## 4.1 MongoDB responsibilities

MongoDB stores:

-   User accounts and profiles.
-   Authentication-related application records and session metadata,
    subject to the selected authentication implementation.
-   Modeling program definitions and configurations.
-   Calculation property definitions.
-   Calculation methods and standard input profiles.
-   Materials and structure metadata.
-   Calculation requests and ownership.
-   Workflow and job metadata.
-   atomate2/jobflow documents and execution metadata.
-   Scientific results and normalized analysis data.
-   Credit accounts and immutable credit ledger entries.
-   Payment-provider references and payment status.
-   Notifications.
-   Administrative configuration and audit logs.
-   Cluster job metadata and monitoring snapshots.
-   File metadata and GridFS file references.

Use MongoDB collections with explicit schemas, validation, indexes, and
versioned document structures.

## 4.2 GridFS responsibilities

Use MongoDB GridFS for persistent binary files, including:

-   User-uploaded CIF files.
-   POSCAR and other structure files.
-   Generated POSCAR/CONTCAR files.
-   INCAR, KPOINTS, and other program input files.
-   OUTCAR, vasprun.xml, OSZICAR, DOSCAR, CHGCAR, WAVECAR, and other
    VASP outputs, subject to storage policy and licensing.
-   CP2K input and output files.
-   CP2K standard output/error logs and restart files, subject to
    policy.
-   Calculation logs.
-   Workflow artifacts.
-   Scientific binary data.
-   Exported result files and reports.

GridFS is persistent storage, not a substitute for a normal filesystem
during active scientific execution. Scientific programs must use
ordinary working directories on configured cluster storage.

Each stored file should have metadata such as:

-   `file_id` (GridFS ID)
-   `filename`
-   `content_type`
-   `file_category`
-   `user_id`
-   `calculation_id`
-   `workflow_id`
-   `job_id`
-   `modeling_program`
-   `created_at`
-   `file_size`
-   `checksum`
-   `is_public`
-   `access_policy`
-   `retention_policy`
-   `source_working_directory` or provenance reference, if appropriate

Do not expose sensitive, licensed, or restricted files such as POTCAR to
unauthorized users. File visibility must be controlled by server-side
authorization.

## 4.3 atomate2/jobflow persistence

Use the MongoDB persistence mechanisms supported by the installed
jobflow/atomate2 versions. Keep the application collections and jobflow
collections in a documented namespace or database arrangement that
avoids collection-name collisions.

Use native jobflow/atomate2 storage for workflow/job/task documents and
scientific task documents where appropriate. Do not duplicate large
scientific documents unnecessarily in application collections.

Maintain stable references between:

-   Application `calculation_id`
-   jobflow workflow UUID
-   jobflow job UUIDs
-   atomate2 task document identifiers
-   SLURM job IDs
-   GridFS file IDs

The exact collection names and storage settings must be confirmed
against the installed versions and tested with a real workflow.

## 4.4 Django and MongoDB integration

Django's built-in ORM does not natively provide standard MongoDB
persistence. Therefore:

-   Use PyMongo-backed repository and service classes for MongoDB
    reads/writes.
-   Do not design ordinary Django ORM models and assume they persist to
    MongoDB.
-   DRF serializers and views may be used, but persistence must go
    through explicit repository/service layers.
-   Authentication must use a MongoDB-compatible implementation.
    Validate compatibility of the selected authentication package before
    adopting it.
-   If a Django component requires relational ORM migrations, do not
    silently introduce SQLite or PostgreSQL. Replace or isolate that
    component with a MongoDB-compatible design.
-   Keep API validation and business logic independent of storage
    implementation where practical.

## 4.5 Transactions, consistency, and idempotency

MongoDB transactions require a replica set or sharded cluster. If the
platform uses multi-document transactions for credit reservations,
payment updates, or submission coordination, deploy MongoDB as a replica
set or sharded cluster and test transaction support.

Design calculation submission to be idempotent. A repeated HTTP request
must not create duplicate paid jobs or reserve credits multiple times.

Use: - Unique submission/idempotency keys. - Explicit request state
transitions. - Atomic single-document updates where possible. - MongoDB
transactions when supported and needed. - Compensating actions/saga
patterns for operations spanning MongoDB and SLURM. - A durable
submission/outbox record to reconcile accepted requests with workflow
creation and SLURM submission. - Reconciliation after service restarts.

Never assume a MongoDB transaction can include a SLURM operation.
Persist intent, perform the external operation, then persist its result
with idempotent recovery.

## 4.6 Background work without Redis

Do not require Redis or a separate message broker.

Implement a MongoDB-backed durable work queue or a controlled worker
service that claims pending tasks using atomic MongoDB operations,
leases, heartbeats, retry counters, and visibility timeouts.

The worker system must support: - Durable task records. - Atomic task
claiming. - Lease expiration and recovery. - Idempotent task
execution. - Retry policies and dead-letter/error states. - Worker
heartbeats. - Concurrency limits. - Graceful shutdown. - Restart
recovery.

Do not assume Celery works with MongoDB as a drop-in broker. If Celery
is considered, prove the broker/backend design and operational
requirements first; it must not introduce Redis or another database as a
required dependency.

------------------------------------------------------------------------

# 5. Application Architecture

Use a modular monolithic architecture initially. Keep clear service
boundaries so individual components can be separated into services later
if justified.

Suggested repository structure:

``` text
automated-materials-platform/
├── frontend/
│   ├── app.py
│   ├── config/
│   ├── pages/
│   │   ├── dashboard/
│   │   ├── submit/
│   │   └── subscription/
│   ├── components/
│   ├── callbacks/
│   ├── services/
│   ├── assets/
│   └── utils/
├── backend/
│   ├── manage.py
│   ├── config/
│   ├── apps/
│   │   ├── accounts/
│   │   ├── materials/
│   │   ├── calculations/
│   │   ├── properties/
│   │   ├── modeling_programs/
│   │   ├── workflows/
│   │   ├── cluster/
│   │   ├── results/
│   │   ├── storage/
│   │   ├── credits/
│   │   ├── payments/
│   │   ├── notifications/
│   │   └── administration/
│   ├── services/
│   ├── repositories/
│   ├── integrations/
│   │   ├── mongodb/
│   │   ├── gridfs/
│   │   ├── atomate2/
│   │   ├── jobflow/
│   │   ├── vasp/
│   │   ├── cp2k/
│   │   ├── abinit/
│   │   ├── aims/
│   │   ├── qchem/
│   │   └── slurm/
│   └── tests/
├── shared/
│   ├── schemas/
│   └── constants/
├── deployment/
│   ├── systemd/
│   ├── scripts/
│   ├── configuration/
│   └── slurm/
├── docs/
├── tests/
├── .env.example
├── .gitignore
└── README.md
```

The exact modules may evolve, but keep the separation between API,
business logic, repositories, workflow orchestration, program adapters,
cluster execution, and storage.

------------------------------------------------------------------------

# 6. Frontend Requirements

The frontend must be a responsive Dash application communicating with
Django REST APIs. Do not connect Dash directly to MongoDB.

Main pages:

1.  Dashboard
2.  Submit Calculation
3.  Subscription / Credits
4.  Account/Profile
5.  Administration (authorized administrators only)

## 6.1 Dashboard

Show the authenticated user's calculations.

List fields: - Calculation name/ID. - Material/formula. - Modeling
program and version. - Selected calculation properties. - Calculation
method/profile. - Submission date. - Workflow status. - Current stage. -
SLURM job status. - Start time. - Completion time. - Scientific
outcome. - Credits reserved/consumed/refunded.

Provide: - Search. - Filtering by program, property, status, and date. -
Sorting and pagination. - Calculation detail view. - Cancel action when
cancellation is allowed. - Archive/delete actions according to retention
policy.

Keep workflow execution status separate from scientific outcome.

Workflow status examples: - Draft - Submitted - Validating - Queued -
Running - Partially completed - Completed - Failed - Cancellation
requested - Cancelled - Recovery required

Scientific outcome examples: - Success - Partial success - Input error -
Convergence error - Execution error - Out of memory - Walltime
exceeded - Numerical instability - Missing dependency - Post-processing
error - Unknown/internal error

A workflow may complete its execution while a requested scientific
property fails validation or post-processing. Model these states
separately.

## 6.2 Calculation detail page

Show: - Material formula and structure. - Interactive structure
viewer. - Modeling program and version. - Calculation method. -
Requested properties. - Full parameter configuration. - Workflow DAG and
stage statuses. - SLURM job IDs and resource allocation. -
Submission/start/end timestamps. - CPU and memory usage when
available. - Credit reservation, deduction, and refund. - Scientific
results. - Input and output file browser. - Logs and diagnostic
information. - Provenance and reproducibility metadata.

## 6.3 Scientific result visualization

Use Plotly and Crystal Toolkit where suitable.

Potential visualizations: - Crystal structures. - Lattice and cell
parameters. - Energy convergence. - Electronic band structures. - DOS
and PDOS. - Phonon dispersion. - Phonon DOS. - Elastic tensor and
derived mechanical properties. - Dielectric tensors. - Optical
spectra. - Molecular dynamics trajectories. - EOS curves. - QHA
temperature-dependent curves. - NEB energy profiles. - Transport
properties.

Only display visualizations when the corresponding result data is
available and validated.

## 6.4 File browser and downloads

Show files grouped by: - Original uploads. - Generated inputs. - Main
outputs. - Scientific results. - Logs. - Restart/checkpoint files. -
Other artifacts.

Support authorized download and streaming from GridFS. Do not load large
files fully into web-server memory. Apply file-size limits, access
control, audit logging, and retention rules.

------------------------------------------------------------------------

# 7. Submit Calculation Page

The Submit page is a guided workflow.

## 7.1 Step 1: Select or upload a material

Support: - CIF (`.cif`) - VASP POSCAR/CONTCAR files - Other structure
formats supported by validated parsers, such as XYZ where appropriate
for molecular workflows

Allow users to: - Upload a structure. - Search/select a material from an
external materials database integration. - Inspect formula, composition,
atom count, lattice, and symmetry information. - Preview the structure
with Crystal Toolkit. - Confirm the structure before calculation.

Store original uploads in GridFS and parsed structure metadata in
MongoDB.

External materials database integration must be optional and use its
supported API, authentication, attribution, and rate limits. Do not
assume an external service is available without configured credentials.

## 7.2 Step 2: Select Modeling Program

The user must select the computational modeling program before selecting
calculation properties.

Initial program candidates: - VASP - CP2K

Future candidates: - ABINIT - FHI-aims - Q-Chem - Additional validated
atomate2-supported engines

The program registry is admin-managed. Only enabled, published,
installed, configured, and validated programs are selectable.

For each program show: - Name and description. - Installed/detected
version. - Availability status. - Supported system types. - Supported
properties. - Available methods. - External dependencies. - Applicable
resource profiles.

### Important distinction

atomate2 is a workflow automation framework, not a computational engine.
VASP and CP2K are computational programs. Use atomate2 integrations
where they exist and are appropriate. For other engines, use a validated
adapter/custom workflow rather than pretending all engines share
identical atomate2 APIs.

## 7.3 Step 3: Dynamically select calculation properties

After program selection, query the backend for the properties supported
by that program.

The frontend must not hardcode the property list.

Each property should show: - Name. - Description. - Category. - Program
compatibility. - Availability status. - Calculation method options. -
Prerequisites. - External dependencies. - Estimated runtime/resources
when available. - Estimated credit cost. - Output and visualization
types.

Allow multiple property selection, category filtering, and search.

If the user changes the modeling program, clear incompatible property
selections and reload: - Property catalog. - Calculation methods. -
Parameter schemas. - Input profiles. - Workflow prerequisites. -
Resource estimates.

Preserve the uploaded structure if it remains compatible; otherwise
explain the incompatibility.

## 7.4 Initial program-specific property catalog

The following are candidate capabilities to investigate. A capability
becomes selectable only after the actual installed implementation,
dependencies, input generation, execution, and output parsing have been
validated.

### A. VASP

Use the installed `atomate2.vasp` integration where applicable.

**Core DFT** - Single-point static energy. - Structural relaxation. -
Tight structural relaxation. - Double structural relaxation. - HSE06
static calculation. - HSE06 structural relaxation.

**Electronic structure** - Electronic band structure. - Uniform band
structure. - High-symmetry line-mode band structure. - HSE06 band
structure. - HSE06 uniform band structure. - HSE06 line-mode band
structure. - DOS and PDOS when generated by the configured workflow. -
Band gap and electronic-structure analysis.

**Response and optical properties** - Dielectric properties. - Optical
properties. - Ferroelectric polarization. - Piezoelectric properties
only when a validated workflow is configured.

**Mechanical and thermodynamic** - Elastic tensor. - Derived elastic
properties. - Equation of state. - Phonon dispersion. - Phonon DOS. -
Quasi-harmonic approximation. - Grüneisen parameters. - Thermal
expansion.

**Specialized workflows** - Defect calculations. - Surface and
adsorption calculations. - NEB and migration barriers. - Electronic
transport using AMSET. - Electron--phonon workflows. - LOBSTER chemical
bonding analysis. - Ab initio molecular dynamics. - Electrode-related
workflows. - Materials Project-compatible workflows.

### B. CP2K

Use the installed `atomate2.cp2k` integration where applicable.

**Core calculations** - Single-point energy. - Geometry optimization. -
Cell optimization. - Double relaxation. - Hybrid-functional
relaxation/static workflows where supported.

**Electronic structure** - Band structure where supported by the
installed integration. - Electronic structure analysis. - Other
validated CP2K electronic-property workflows.

**Molecular and dynamical** - Molecular dynamics. - Structural and
electronic outputs supported by the configured CP2K tasks.

**Potential extended properties** - Phonons. - Elastic properties. -
Dielectric/response properties. - Thermodynamic properties.

Do not expose a potential extended property until its complete CP2K
workflow and analysis path has been implemented and tested. Do not reuse
VASP-only Makers for CP2K.

### C. ABINIT

If enabled later, investigate the installed `atomate2.abinit`
capabilities, including: - Single-point energy. - Structural
relaxation. - Electronic structure. - Band structure. - Phonons and
vibrational calculations where supported. - Dielectric and response
calculations where supported.

### D. FHI-aims

If enabled later, investigate the installed `atomate2.aims`
capabilities, including: - Single-point energy. - Structural
relaxation. - Electronic structure. - Band structure. - Phonons through
a compatible validated integration. - Other supported workflows.

### E. Q-Chem

If enabled later, use the installed `atomate2.qchem` integration for
supported molecular/finite-system calculations, such as: - Single-point
energy. - Molecular geometry optimization. - Frequency calculations. -
Vibrational frequencies. - Potential energy surface scans. - Force
calculations. - Transition-state calculations, where supported.

Do not offer periodic crystal properties through a molecular code unless
an actual supported workflow exists.

### F. Interatomic potentials and force fields

If supported and configured, provide a separate category for: - MACE. -
CHGNet. - M3GNet. - Other supported machine-learning interatomic
potentials. - Classical force fields.

Clearly distinguish these from first-principles electronic-structure
calculations. Never label a force-field result as a direct DFT result.

## 7.5 Step 4: Select calculation method

Calculation properties describe what the user wants to calculate.
Calculation methods describe how the engine performs the calculation.

Examples:

**VASP methods** - PBE. - PBEsol. - PBE+U. - r2SCAN. - HSE06. - Other
configured and validated methods.

**CP2K methods** - Supported GGA functionals such as PBE. - Hybrid
functionals where configured. - GPW/GAPW approaches where supported. -
Program-specific basis sets, pseudopotentials, and cutoffs.

**ABINIT/FHI-aims/Q-Chem** - Only methods supported by the configured
program and installed version.

Do not present the examples as guaranteed capabilities. The program
registry must determine actual availability.

## 7.6 Step 5: Standard or custom input parameters

For each selected program and property: - Offer administrator-defined
standard profiles. - Allow custom parameters if the user has
permission. - Show parameter descriptions. - Show default and
recommended values. - Show units and allowed ranges. - Validate
parameter types and constraints. - Dynamically display only relevant
parameters. - Detect incompatible combinations. - Preserve exact inputs
for reproducibility.

Each engine must have its own parameter schema. Never reuse VASP INCAR
parameters for CP2K, ABINIT, FHI-aims, or Q-Chem.

## 7.7 Step 6: Workflow plan and estimate

Before submission, show: - Requested properties. - Selected modeling
program and method. - Required calculation stages. - Workflow dependency
graph. - Reusable compatible calculations. - Estimated CPU and memory. -
Estimated walltime. - Selected SLURM partition/queue. - Estimated credit
cost. - Warnings and validation results.

Allow the user to confirm or return to edit the request.

------------------------------------------------------------------------

# 8. Modeling Program Registry and Adapters

Implement a program-independent orchestration interface with
program-specific adapters.

Suggested components:

-   `ModelingProgramRegistry`
-   `VaspAdapter`
-   `Cp2kAdapter`
-   `AbinitAdapter`
-   `AimsAdapter`
-   `QChemAdapter`
-   `ForceFieldAdapter`
-   `CalculationPropertyRegistry`
-   `CalculationMethodRegistry`
-   `ParameterSchemaRegistry`
-   `WorkflowPlanner`
-   `WorkflowValidator`
-   `WorkflowOptimizer`
-   `ResourceEstimator`
-   `SlurmExecutionManager`
-   `ResultParserRegistry`

Each adapter should expose a consistent interface for: - Program
availability checks. - Version detection. - Executable validation. -
Structure validation/conversion. - Supported property discovery. -
Method discovery. - Parameter validation. - Input generation. - Workflow
construction. - Job submission integration. - Output parsing. - Result
normalization. - Provenance capture.

Use actual installed atomate2/jobflow APIs. Do not invent Maker class
names or assume a workflow exists because a property is theoretically
calculable.

Keep custom workflow implementations in version-controlled Python
modules. MongoDB stores configuration and references, not arbitrary
executable Python code.

------------------------------------------------------------------------

# 9. Calculation Property Administration

Create an administrator interface called **Calculation Property
Management**.

Administrators must be able to: - Add/edit properties. - Enable/disable
and publish/unpublish properties. - Assign categories. - Associate
properties with one or more modeling programs. - Configure a separate
workflow implementation for each program. - Configure
Makers/jobs/workflow factories. - Configure prerequisites and
calculation stages. - Configure compatible calculation reuse rules. -
Configure calculation methods. - Configure parameter schemas and
standard profiles. - Configure external dependencies. - Configure
supported material/system types. - Configure resource requirements. -
Configure credit pricing. - Configure outputs and visualization. - Mark
properties experimental, production-ready, unavailable, or under
maintenance. - Test workflows before publication. - View execution
errors, diagnostic information, and usage statistics.

A property may be supported by multiple programs, but each program must
have its own validated implementation and parameter schema.

## 9.1 Modeling Program Management

Create an administrator interface called **Modeling Program
Management**.

Administrators must be able to: - Register a program. - Enable/disable
it. - Configure executable path and version. - Configure environment
modules and environment variables. - Configure software license settings
securely. - Configure SLURM submission templates and partitions. -
Configure CPU, memory, walltime, and resource limits. - Configure
atomate2 integration module. - Configure program-specific profiles and
methods. - Configure required external packages. - Run executable
checks. - Run validation workflows. - Review installation and execution
diagnostics. - Approve a program for production.

Do not hardcode cluster paths, partition names, module names, license
paths, or executable locations in application code.

------------------------------------------------------------------------

# 10. Workflow Planning and Optimization

The workflow manager is a central platform component.

When a user selects multiple properties, it must: 1. Validate the
selected program and properties. 2. Resolve prerequisites. 3. Build a
directed acyclic graph (DAG). 4. Identify shared calculation stages. 5.
Detect reusable completed calculations. 6. Check compatibility of
candidate reused results. 7. Estimate resource requirements and credits.
8. Present the plan. 9. Persist the accepted workflow request. 10.
Submit the workflow through the configured execution mechanism.

Example workflows:

**Band structure** - Structure validation. - Geometry relaxation if
needed. - Static SCF calculation. - Non-SCF band-path calculation. -
Band structure parsing and visualization.

**Phonons** - Structure validation. - Tight relaxation if needed. -
Supercell generation. - Displacement/force calculations. - Phonon
analysis. - Band and DOS visualization.

**Elastic tensor** - Structure preparation/relaxation. - Strain
generation. - Strain-dependent calculations. - Elastic tensor fitting. -
Derived mechanical analysis.

**EOS** - Structure preparation. - Multiple volume-dependent
calculations. - EOS fitting. - Equilibrium properties extraction.

**QHA** - Multiple volume-dependent structures. - Phonon calculations
for required volumes. - Thermodynamic analysis over temperature/volume.

**AMSET** - Compatible electronic-structure calculations. - Required
wavefunction/band/structure data preparation. - AMSET transport
analysis.

**LOBSTER** - Compatible VASP calculation. - Required basis/potential
configuration. - LOBSTER analysis. - Bonding result extraction.

Reuse only scientifically compatible calculations. Compatibility must
account for: - Initial and final structure. - Composition and
ordering. - Modeling program and version. - Exchange-correlation
functional. - Pseudopotential/basis set. - Hubbard U settings. - Spin
and magnetic settings. - K-point settings. - Cutoff and convergence
thresholds. - Smearing and occupation settings. - Relevant
workflow-specific parameters. - Software and workflow versions.

Never reuse results solely because the chemical formula matches.

------------------------------------------------------------------------

# 11. Workflow Execution and SLURM Integration

Implement a dedicated SLURM integration.

Required commands/interfaces include: - `sbatch` - `squeue` - `sacct` -
`scancel` - `sinfo` - `scontrol`

Use safe argument construction and validated configuration. Never
execute arbitrary user-provided shell commands.

## 11.1 Submission

The workflow manager must: - Validate the request. - Persist submission
intent in MongoDB. - Reserve credits. - Create the jobflow/atomate2
workflow. - Generate execution specifications. - Submit SLURM jobs. -
Persist SLURM job IDs. - Update workflow states. - Recover safely if a
process crashes between steps.

## 11.2 Monitoring

Monitor: - Pending jobs. - Running jobs. - Completed jobs. - Failed
jobs. - Cancelled jobs. - Node/partition availability. - CPU and memory
use when available. - Elapsed time. - Exit codes. - Walltime and
memory-limit failures.

Do not query SLURM excessively. Use configurable polling intervals and
efficient batch queries.

## 11.3 Cancellation

A cancellation request must: - Verify ownership and permission. - Check
whether the workflow is cancellable. - Identify active SLURM jobs. -
Cancel relevant jobs with `scancel`. - Update workflow state. - Preserve
completed outputs. - Stop downstream jobs where appropriate. - Apply the
configured credit refund policy.

## 11.4 Recovery and reconciliation

After backend/worker restart: - Find workflows with incomplete or stale
states. - Query SLURM for known job IDs. - Reconcile actual scheduler
state with MongoDB. - Recover expired worker leases. - Resume eligible
workflows. - Avoid duplicate submissions. - Mark irrecoverable states
for administrator review.

------------------------------------------------------------------------

# 12. Results and Scientific Data

Persist normalized result data in MongoDB and large/binary files in
GridFS.

Capture, where applicable: - Initial/final structures. - Total energy. -
Forces. - Stress. - Lattice parameters. - Volume. - Magnetic moments. -
Band structure. - DOS/PDOS. - Phonon bands and DOS. - Elastic tensors. -
Dielectric tensors. - Optical spectra. - EOS fitting results. -
Thermodynamic properties. - Transport properties. - Defect and
adsorption results. - NEB energy profiles. - Molecular dynamics
trajectories.

Each result must include provenance: - Calculation ID. - Workflow/job
IDs. - Program and version. - atomate2/jobflow versions. - Method and
functional. - Input parameters. - Structure identifiers. -
Basis/pseudopotential references and versions, subject to licensing. -
Software dependencies. - SLURM allocation and job IDs. - Start/end
timestamps. - Parser version. - Result creation timestamp.

Do not silently mix results produced by different methods or program
versions.

------------------------------------------------------------------------

# 13. Suggested REST API

All endpoints must validate authentication, authorization, ownership,
input schemas, and program/property availability.

## 13.1 Authentication

-   `POST /api/v1/auth/register/`
-   `POST /api/v1/auth/login/`
-   `POST /api/v1/auth/logout/`
-   `POST /api/v1/auth/password-reset/`
-   `GET /api/v1/auth/me/`

## 13.2 Materials

-   `POST /api/v1/materials/upload/`
-   `GET /api/v1/materials/search/`
-   `GET /api/v1/materials/{material_id}/`
-   `GET /api/v1/materials/{material_id}/structure/`

## 13.3 Modeling programs

-   `GET /api/v1/modeling-programs/`
-   `GET /api/v1/modeling-programs/{program_id}/`
-   `GET /api/v1/modeling-programs/{program_id}/properties/`
-   `GET /api/v1/modeling-programs/{program_id}/methods/`
-   `GET /api/v1/modeling-programs/{program_id}/profiles/`
-   `GET /api/v1/modeling-programs/{program_id}/parameters/{property_id}/`
-   `POST /api/v1/modeling-programs/{program_id}/validate/`

## 13.4 Properties and profiles

-   `GET /api/v1/properties/`
-   `GET /api/v1/properties/{property_id}/`
-   `GET /api/v1/profiles/`
-   `GET /api/v1/profiles/{profile_id}/`

## 13.5 Calculations

-   `POST /api/v1/calculations/validate/`
-   `POST /api/v1/calculations/estimate/`
-   `POST /api/v1/calculations/plan/`
-   `POST /api/v1/calculations/submit/`
-   `GET /api/v1/calculations/`
-   `GET /api/v1/calculations/{calculation_id}/`
-   `POST /api/v1/calculations/{calculation_id}/cancel/`

## 13.6 Results and files

-   `GET /api/v1/calculations/{calculation_id}/results/`
-   `GET /api/v1/calculations/{calculation_id}/files/`
-   `GET /api/v1/calculations/{calculation_id}/files/{file_id}/download/`
-   `GET /api/v1/calculations/{calculation_id}/structures/`
-   `GET /api/v1/calculations/{calculation_id}/bands/`
-   `GET /api/v1/calculations/{calculation_id}/dos/`

## 13.7 Credits and payments

-   `GET /api/v1/credits/balance/`
-   `GET /api/v1/credits/transactions/`
-   `GET /api/v1/subscriptions/packages/`
-   `POST /api/v1/payments/create/`
-   `POST /api/v1/payments/webhook/`

## 13.8 Cluster

-   `GET /api/v1/cluster/status/`
-   `GET /api/v1/cluster/partitions/`
-   `GET /api/v1/cluster/jobs/`

## 13.9 Administration

Provide protected APIs for: - Modeling program management. - Property
management. - Calculation method management. - Profile management. -
Cluster configuration. - Credit pricing. - User management. - Audit
logs. - Workflow diagnostics.

------------------------------------------------------------------------

# 14. MongoDB Collections

Use explicit collection names and document schemas. Suggested
collections:

## Application collections

-   `users`
-   `user_profiles`
-   `materials`
-   `structures`
-   `modeling_programs`
-   `calculation_properties`
-   `calculation_methods`
-   `calculation_profiles`
-   `calculation_requests`
-   `calculation_ownership`
-   `workflow_links`
-   `calculation_results`
-   `cluster_jobs`
-   `worker_tasks`
-   `worker_leases`
-   `credit_accounts`
-   `credit_ledger`
-   `payment_records`
-   `notifications`
-   `admin_settings`
-   `audit_logs`

## atomate2/jobflow collections

Use the collections required by the installed jobflow/atomate2 MongoDB
persistence implementation. Confirm exact names and configuration
against the installed versions. Keep them separate from application
collection names.

## GridFS

Use a clearly named GridFS bucket, such as `calculation_files`, for
persistent uploads and outputs. Configure file metadata and indexes.
Large file reads must be streamed.

## Indexes and validation

Create indexes for: - User IDs. - Calculation IDs. - Workflow UUIDs. -
Job UUIDs. - SLURM job IDs. - Program IDs. - Property IDs. - Status and
timestamp queries. - Credit ledger ownership and transaction IDs. -
GridFS metadata lookups. - Idempotency keys.

Use unique indexes where required. Add MongoDB schema validation for
critical collections and version document schemas over time.

------------------------------------------------------------------------

# 15. Credits, Subscriptions, and Payments

The platform should use a credit system.

Required functionality: - Credit packages. - User balance. - Credit
purchase. - Credit reservation before calculation submission. - Final
consumption based on configured policy. - Refund of unused
reservations. - Refund rules for failed or cancelled jobs. - Transaction
history. - Administrative credit adjustments with audit logs. -
Payment-provider integration.

Use an immutable credit ledger. Do not rely only on a mutable balance
field.

A submission must not be accepted if the user lacks sufficient available
credits. Credit reservation and submission state must be idempotent.

Payment card data must not be stored directly. Use a payment provider
and store only provider references, transaction IDs, status, and
required reconciliation metadata.

------------------------------------------------------------------------

# 16. Security and Access Control

Implement: - Secure authentication. - Role-based access control. - User
ownership checks on every calculation and file endpoint. -
Administrator-only configuration endpoints. - Secure secrets
management. - HTTPS in production. - Upload size/type validation. -
Structure parser validation. - Input parameter validation. - Safe
subprocess invocation. - No arbitrary user shell commands. - SLURM
resource limits. - File access policies. - GridFS streaming and
authorization. - Sensitive-file restrictions. - Audit logging. - Rate
limiting where appropriate. - CSRF protection for browser sessions. -
Secure payment webhook verification. - Backup encryption and access
restrictions.

Treat uploaded structures and all user-provided input as untrusted.

Do not expose MongoDB directly to the public internet. Restrict database
network access to authorized application and worker hosts.

------------------------------------------------------------------------

# 17. Logging, Monitoring, and Administration

Provide structured logs with correlation identifiers: - `request_id` -
`user_id` - `calculation_id` - `workflow_id` - `job_id` - `slurm_job_id`

Monitor: - API health. - MongoDB connectivity. - GridFS storage usage. -
Worker health and queue depth. - Workflow state. - SLURM scheduler
state. - Cluster nodes and partitions. - Calculation success/failure
rates. - Runtime and resource consumption. - Credit reservation and
settlement errors.

The administration dashboard should provide: - User management. -
Program availability. - Property availability. - Worker health. -
Cluster status. - Workflow diagnostics. - Failed calculation review. -
Credit and payment audit. - Storage usage. - System configuration.

------------------------------------------------------------------------

# 18. Configuration and Environment Management

Use environment variables and administrator-managed configuration for: -
MongoDB URI and database name. - GridFS bucket name. - MongoDB
TLS/authentication options. - Django secret key. - Allowed hosts and
CORS/CSRF settings. - Dash/backend API URL. - HPC working directory. -
Shared filesystem configuration. - SLURM partitions and resource
defaults. - Program executable paths. - Environment modules. - License
configuration. - atomate2/jobflow storage configuration. - Worker
concurrency and lease settings. - Credit pricing. - File retention
policies.

Provide `.env.example` with placeholders only. Never commit credentials,
license keys, private keys, or production secrets.

------------------------------------------------------------------------

# 19. Testing and Validation

Implement automated tests at several levels.

## Unit tests

-   MongoDB repositories.
-   GridFS upload/download.
-   Authentication and authorization.
-   Property registry.
-   Program registry.
-   Parameter validation.
-   Workflow planning.
-   Credit ledger.
-   Idempotency.
-   Result parsers.

## Integration tests

-   Django API with MongoDB.
-   GridFS streaming.
-   jobflow persistence.
-   atomate2 integration.
-   Worker task claiming and recovery.
-   SLURM submission and status parsing.
-   Cancellation and reconciliation.
-   Payment webhook handling.

## Scientific validation tests

For each program/property integration: - Validate generated input. - Run
a small known reference calculation. - Check program exit status. -
Parse output. - Compare selected results with expected tolerances. -
Verify provenance. - Verify output persistence in GridFS. - Verify
workflow recovery behavior.

Use small test structures and short jobs for CI. Do not require
production-scale HPC calculations for every code test.

------------------------------------------------------------------------

# 20. Development Milestones

## Milestone 1 --- Foundation

-   Repository structure.
-   Python 3.12 environments.
-   Dash 4.0 frontend.
-   Django/DRF backend.
-   MongoDB-only persistence layer.
-   GridFS integration.
-   Authentication.
-   Basic REST API.
-   Configuration and logging.

## Milestone 2 --- Materials and submission UI

-   CIF/POSCAR upload.
-   Structure parsing.
-   Crystal Toolkit preview.
-   Modeling program selector.
-   Dynamic property catalog API.
-   Parameter schema rendering.
-   Standard input profiles.
-   Request validation.

## Milestone 3 --- First end-to-end VASP workflow

Implement geometry optimization only: 1. Upload CIF/POSCAR. 2. Preview
structure. 3. Select VASP. 4. Select geometry optimization. 5. Select
standard/custom VASP parameters. 6. Submit through REST API. 7. Validate
and persist request in MongoDB. 8. Reserve credits. 9. Create
atomate2/jobflow workflow. 10. Submit to SLURM. 11. Monitor job. 12.
Parse optimized structure and results. 13. Store output files in GridFS.
14. Display results and allow authorized downloads.

## Milestone 4 --- Workflow engine

-   Property registry.
-   Program adapter interface.
-   Workflow DAG planning.
-   Shared prerequisite detection.
-   Safe result reuse.
-   Resource estimation.
-   Workflow recovery.

## Milestone 5 --- Additional VASP properties

-   Static energy.
-   Band structure.
-   DOS.
-   Elastic.
-   Phonons.
-   Dielectric.
-   EOS.
-   Optical and advanced workflows as validated.

## Milestone 6 --- CP2K integration

-   CP2K program registry entry.
-   Executable and version checks.
-   CP2K adapter.
-   Geometry optimization.
-   Static calculation.
-   Other CP2K properties as validated.
-   Program-specific parameter schemas and profiles.

## Milestone 7 --- Dashboard and results

-   Calculation history.
-   Workflow/SLURM status.
-   Scientific outcome classification.
-   Result visualizations.
-   GridFS file browser.
-   Cancellation and recovery.

## Milestone 8 --- Credits and payments

-   Credit ledger.
-   Reservations and settlements.
-   Packages.
-   Payment integration.
-   Refund policies.

## Milestone 9 --- Administration and production hardening

-   Program management.
-   Property management.
-   Cluster configuration.
-   Audit logs.
-   Monitoring.
-   Backup and restore.
-   Security review.
-   Load and failure testing.

------------------------------------------------------------------------

# 21. First End-to-End Acceptance Criteria

The first production-quality milestone is VASP geometry optimization.

It is complete only when all of the following work:

1.  A user can authenticate.
2.  A user can upload a valid CIF or POSCAR.
3.  The structure is parsed and previewed.
4.  The user can select VASP.
5.  The user sees geometry optimization as an available property.
6.  The user can select a standard or custom input profile.
7.  The backend validates the program, structure, and parameters.
8.  The backend estimates resources and credits.
9.  The user confirms submission.
10. The application reserves credits exactly once.
11. The calculation request is persisted in MongoDB.
12. A real atomate2/jobflow workflow is created using supported APIs.
13. The workflow is submitted to SLURM.
14. VASP executes on a compute node, never on the login node.
15. The application tracks the SLURM job.
16. The optimized structure and scientific results are parsed.
17. Persistent output files are stored in GridFS.
18. Workflow status and scientific outcome are updated separately.
19. The user can view the optimized structure and results.
20. The user can download authorized files.
21. Restarting the backend does not cause duplicate job submission.
22. Credits are settled according to the configured policy.
23. All actions and provenance are auditable.

------------------------------------------------------------------------

# 22. Instructions for Claude AI

Use this document as the authoritative project specification.

Before implementing: 1. Inspect the installed versions and official
documentation for Python, Dash, Django, DRF, MongoDB, PyMongo, GridFS,
atomate2, jobflow, pymatgen, VASP, CP2K, and SLURM. 2. Verify actual
atomate2 engine integrations and APIs. Do not invent Maker classes,
module names, or workflow capabilities. 3. Explicitly identify any
feature that requires a custom workflow or external dependency. 4.
Preserve the MongoDB-only architecture. Do not add PostgreSQL, SQLite,
Redis, or another database/broker. 5. Design MongoDB repositories and
GridFS storage before implementing application features. 6. Do not
assume Django ORM models persist to MongoDB. 7. Implement the VASP
geometry optimization milestone first. 8. Keep program/property catalogs
dynamic and administrator-managed. 9. Keep all cluster-specific
configuration out of hardcoded application code. 10. Never run
production VASP/CP2K calculations on the login/head node. 11. Add tests
for every persistence, workflow, scheduler, and recovery component. 12.
Implement in small, testable phases and keep documentation updated.

When a requirement cannot be supported by the installed software or
configured HPC environment, explain the limitation and propose a
validated implementation path rather than silently simulating support.
