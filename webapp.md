# Web-Based Materials Modeling Platform
## Project Description and Software Requirements

## 1. Project Overview

Develop a production-quality web-based platform that allows users to submit, manage, monitor, and analyze computational materials science calculations through an intuitive web interface.

The application will act as a user-facing layer between users and an existing HPC-based computational materials science environment.

Users should not need direct access to Linux terminals, VASP, CP2K, atomate2, jobflow, MongoDB, or SLURM. They should be able to request calculations through the web application.

The application will:

1. Allow users to upload or select crystal structures.
2. Allow users to select a computational modeling program, such as VASP or CP2K.
3. Display calculation properties supported by the selected program.
4. Allow users to select calculation methods, profiles, and parameters.
5. Validate calculation requests.
6. Estimate computational resources and credit costs.
7. Generate calculation workflows using atomate2/jobflow integrations where supported.
8. Submit workflows to the HPC cluster through SLURM.
9. Monitor workflow and job execution.
10. Retrieve, store, and display calculation results.
11. Provide account, subscription, credit, and calculation management.
12. Provide administrative tools to manage users, programs, properties, workflows, and application configuration.

**Important infrastructure boundary:** MongoDB, GridFS, atomate2, jobflow, VASP, CP2K, Python environments, and SLURM will be installed and configured separately by the system administrator. This project is only the web application and its integration layer. Do not include infrastructure installation or HPC provisioning as part of the application development scope.

---

## 2. Technology Stack

Use the following application technologies:

| Component | Technology |
|---|---|
| Frontend | Python Dash 4.0 |
| UI components | Dash Bootstrap Components |
| Structure visualization | Crystal Toolkit |
| Plotting | Plotly |
| Backend | Django |
| REST API | Django REST Framework |
| Database access | PyMongo |
| Workflow integration | atomate2 and jobflow |
| HPC submission | SLURM command-line integration |
| File storage | Existing MongoDB GridFS storage |
| Programming language | Python 3.12 |

Use the existing MongoDB and atomate2/jobflow installations. Do not provision or reinstall them as part of this project.

Django ORM must not be assumed to provide native MongoDB persistence. Implement database operations through a clearly separated PyMongo repository/service layer.

The Dash frontend must communicate with the Django REST API. It must never access MongoDB directly.

---

## 3. Application Architecture

Implement the application as logically separated components.

### 3.1 Frontend

The Dash frontend provides the user interface.

Responsibilities:
- Authentication screens.
- Dashboard.
- Structure upload and selection.
- Calculation submission.
- Calculation monitoring.
- Results visualization.
- Credit and subscription management.
- User profile management.
- Administrative interface.

### 3.2 Backend API

Django REST Framework provides the application API.

Responsibilities:
- User authentication and authorization.
- User and calculation management.
- Modeling program and property catalogs.
- Calculation validation.
- Parameter validation.
- Resource and credit estimation.
- Workflow planning.
- Workflow submission.
- HPC status monitoring.
- Results and file access.
- Administrative operations.

### 3.3 Workflow Integration Layer

Create a dedicated integration layer between Django and atomate2/jobflow.

Responsibilities:
- Convert validated user requests into workflow specifications.
- Select the appropriate workflow implementation.
- Construct atomate2/jobflow workflows.
- Submit workflows through the configured jobflow/SLURM integration.
- Track workflow identifiers and job identifiers.
- Monitor workflow execution.
- Handle failures, cancellation, and recovery.
- Extract and normalize calculation results.

Do not put workflow construction logic directly inside Dash callbacks or Django API views.

### 3.4 Database and File Integration

Assume MongoDB collections and GridFS configuration done for atomate2.

The application should:
- Reuse existing atomate2/jobflow records as the source of truth for native workflow execution data.
- Store application-specific users, calculation ownership, configuration, credits, and references in application-specific collections.
- Store file references and metadata without duplicating large calculation files.
- Use the existing GridFS storage for files according to the installed environment's conventions.
- Avoid modifying or duplicating atomate2's native records unnecessarily.

---

## 4. User Interface

The application must have the following primary pages.

### 4.1 Login and Registration

Features:
- User registration.
- Login and logout.
- Password reset.
- Email verification if enabled.
- Session management.
- Role-based access.
- Account status.

Roles:
- Regular user.
- Administrator.

### 4.2 User Dashboard

The dashboard should display:

- Total calculations.
- Running calculations.
- Queued calculations.
- Completed calculations.
- Failed calculations.
- Available credits.
- Recent calculation activity.
- Recent results.
- Notifications.

Provide searchable and filterable calculation tables.

Calculation table columns:

| Field | Description |
|---|---|
| Calculation ID | Unique application calculation ID |
| Material | Material name or formula |
| Modeling program | VASP, CP2K, etc. |
| Properties | Requested calculation properties |
| Method | Selected computational method |
| Status | Application workflow status |
| Submitted | Submission timestamp |
| Completed | Completion timestamp |
| Credits | Estimated or consumed credits |

Users must only see calculations they own or have explicitly been authorized to access.

### 4.3 Submit Calculation

This is the most important application page.

Build a guided, multi-step calculation submission interface.

#### Step 1: Select a Material

Allow users to:

- Upload a CIF file.
- Upload a POSCAR or CONTCAR file.
- Search for materials through supported external materials databases.
- Select a previously uploaded material.
- Preview the crystal structure.

Use Crystal Toolkit for interactive structure visualization.

Validate:
- File type.
- File size.
- Structure readability.
- Lattice parameters.
- Atomic species.
- Periodic structure validity.

#### Step 2: Select Modeling Program

Display available computational programs.

Examples:
- VASP.
- CP2K.
- ABINIT.
- FHI-aims.
- Other programs enabled by an administrator.

Important distinction:

A modeling program is the actual computational engine. atomate2 is the workflow automation framework and is not itself a computational engine.

The application must use the appropriate workflow integration for each program.

#### Step 3: Select Calculation Properties

After the user selects a modeling program, dynamically retrieve the properties supported by that program.

Example property categories:

**Electronic properties**
- Static total energy.
- Geometry optimization.
- Band structure.
- Density of states.
- Projected density of states.
- Band gap.

**Structural properties**
- Lattice optimization.
- Elastic tensor.
- Equation of state.

**Vibrational properties**
- Phonon dispersion.
- Phonon density of states.
- Vibrational thermodynamics.

**Advanced properties**
- Dielectric properties.
- Optical properties.
- Piezoelectric properties.
- Molecular dynamics.
- Nudged elastic band calculations.
- Defect calculations.
- Surface and adsorption calculations.

This is an illustrative catalog, not a promise that every property is supported by every program.

Only expose properties that have a validated execution and result-extraction implementation for the selected program and installed environment.

Allow users to select multiple compatible properties in one calculation request.

If a user changes the selected program, clear incompatible selections and reload the available properties, methods, parameters, and profiles.

#### Step 4: Select Calculation Method

Display calculation methods appropriate to the selected program and property.

Examples may include:
- PBE.
- PBEsol.
- SCAN.
- HSE06.
- Other supported exchange-correlation or computational methods.

The available methods must be dynamically defined by the backend.

Do not hardcode the same methods for all computational programs.

#### Step 5: Select Calculation Profile

Provide predefined calculation profiles such as:

- Quick.
- Standard.
- Accurate.
- High accuracy.
- Custom.

Each profile should contain program-specific parameter defaults.

For example, VASP profiles may define INCAR, KPOINTS, and other VASP-related settings, while CP2K profiles must define their own CP2K-specific settings.

Never apply VASP parameters to CP2K or vice versa.

#### Step 6: Custom Parameters

Allow advanced users to modify supported calculation parameters.

For every parameter, display:
- Parameter name.
- Description.
- Default value.
- Recommended value.
- Allowed values or ranges.
- Unit, if applicable.
- Validation rules.

The parameter interface must update dynamically according to:
- Selected modeling program.
- Selected property.
- Selected method.
- Selected calculation profile.

Validate parameters on the backend before submission.

Do not allow arbitrary shell commands or unrestricted execution code.

#### Step 7: Workflow Preview

Before submission, show the user a workflow preview.

Display:
- Requested properties.
- Workflow stages.
- Dependencies between stages.
- Stages that can be shared between properties.
- Compatible existing results that can potentially be reused.
- Expected resource requirements.
- Estimated runtime.
- Estimated credit cost.

Use a visual workflow DAG.

For example, a band structure request might contain:

1. Structure validation.
2. Geometry optimization, if required.
3. Static self-consistent calculation.
4. Non-self-consistent band structure calculation.
5. Result extraction and visualization.

A phonon request might contain:

1. Structure validation.
2. Geometry optimization.
3. Supercell generation.
4. Displacement calculations.
5. Force collection.
6. Phonon analysis.
7. Result extraction.

#### Step 8: Review and Submit

Show a complete summary of the calculation request.

The user must confirm:
- Material.
- Modeling program.
- Requested properties.
- Methods.
- Calculation profile.
- Custom parameters.
- Resource estimate.
- Credit estimate.

After confirmation:
- Validate the request.
- Check account status and available credits.
- Reserve credits if the credit system is enabled.
- Create the application calculation record.
- Generate the workflow.
- Submit it through the workflow integration layer.
- Return a unique calculation ID.

Submission must be idempotent to prevent duplicate calculations from repeated requests.

### 4.4 Calculation Detail Page

Each calculation must have a dedicated detail page.

Display:

**Calculation information**
- Calculation ID.
- User.
- Material and structure.
- Modeling program and version.
- Requested properties.
- Computational method.
- Calculation profile.
- Parameters.

**Execution information**
- Workflow ID.
- Workflow stages.
- Stage status.
- SLURM job IDs.
- Queue information.
- Submission timestamp.
- Start timestamp.
- Completion timestamp.
- CPU and memory usage, where available.

**Results**
- Total energy.
- Optimized structure.
- Lattice parameters.
- Band gap.
- Electronic bands.
- DOS and PDOS.
- Other property-specific results.

**Files**
- Input files.
- Output files.
- Log files.
- Restart files.
- Parsed result files.

**Diagnostics**
- Error messages.
- Failed workflow stage.
- Convergence information.
- Execution logs.
- Failure classification.

Provide controls to:
- Cancel a calculation.
- Download permitted files.
- View results.
- View workflow history.
- Retry eligible failed calculations.

Sensitive or licensed files, such as VASP POTCAR files, must not be exposed for download unless explicitly authorized.

### 4.5 Results Visualization

Use Plotly and Crystal Toolkit.

Provide visualization components for supported result types:

- Crystal structures.
- Lattice parameters.
- Geometry optimization convergence.
- Energy convergence.
- Band structures.
- Density of states.
- Phonon dispersion.
- Phonon density of states.
- Elastic properties.
- Dielectric and optical properties.
- Molecular dynamics trajectories.
- Equation-of-state curves.
- NEB energy profiles.
- Other supported property-specific results.

Visualization components should be reusable and should receive normalized result data from backend APIs.

### 4.6 Credits and Subscription

Provide a user-facing credit management page.

Features:
- Current credit balance.
- Available subscription packages.
- Credit purchase.
- Credit transaction history.
- Reserved credits.
- Consumed credits.
- Refund history.

The application should support a configurable pricing model.

Example:
- Static calculation: configurable cost.
- Geometry optimization: configurable cost.
- Band structure: configurable cost.
- Phonon calculation: configurable cost.
- Advanced calculations: configurable cost.

Credit pricing must be managed by administrators, not hardcoded in the frontend.

Use an immutable credit ledger and idempotent credit operations.

Payment processing should use a supported payment provider. Never store raw payment card information.

### 4.7 Account/Profile

Users should be able to:
- View account information.
- Update profile information.
- Change password.
- View subscription.
- View credit balance.
- View calculation history.
- Manage notification preferences.

---

## 5. Administrative Interface

Create a separate administrator interface with role-based access restrictions.

Administrators should be able to manage the application without directly editing database documents.

### 5.1 User Management

Features:
- View registered users.
- Search users.
- View user details.
- Enable or disable accounts.
- Assign roles.
- View calculation history.
- View credit balances.
- Adjust credits with an audit record.
- View account activity.

### 5.2 Modeling Program Management

Create an administrative registry for computational programs.

For each program, configure:
- Program name.
- Unique program identifier.
- Description.
- Enabled or disabled status.
- Installed version information.
- Supported calculation properties.
- Supported methods.
- Parameter schemas.
- Available profiles.
- Workflow implementation identifier.
- Resource constraints.
- Validation status.

The web application should consume program configuration through the backend.

Actual executable paths, module names, licenses, and HPC installation details are maintained outside this project by the HPC administrator. The application may read relevant integration configuration but must not attempt to install or configure computational software.

### 5.3 Property Management

Administrators must be able to manage the calculation property catalog.

For each property, define:
- Property name.
- Unique property identifier.
- Description.
- Category.
- Supported modeling programs.
- Supported methods.
- Workflow implementation.
- Required input data.
- Prerequisite stages.
- Parameter schema.
- Available profiles.
- Resource estimation rules.
- Credit pricing.
- Expected output types.
- Visualization types.
- Enabled or disabled status.
- Validation and maturity status.

A property must not be published for users until its workflow implementation has been validated.

### 5.4 Calculation Management

Administrators should be able to:
- View all calculations.
- Filter by user, program, property, status, and date.
- View workflow details.
- View SLURM job information.
- View execution logs.
- Cancel eligible calculations.
- Retry eligible calculations.
- Inspect failed stages.
- Review resource consumption.
- Review credit consumption.

### 5.5 Workflow Management

Provide administrative tools for:
- Viewing workflow definitions.
- Enabling or disabling workflow implementations.
- Configuring property dependencies.
- Reviewing workflow stages.
- Viewing workflow execution history.
- Reviewing failure and recovery information.
- Managing workflow implementation versions.

Workflow implementation code must remain in version-controlled Python modules. Do not store executable Python code in MongoDB or allow administrators to enter arbitrary code through the web interface.

### 5.6 Resource and Credit Management

Administrators can configure:
- Credit prices.
- Resource estimation policies.
- User resource limits.
- Maximum calculation walltime.
- Maximum CPU and memory requests.
- Calculation concurrency limits.
- User submission limits.

These are application policies. Actual HPC partition and scheduler constraints remain controlled by the HPC environment.

### 5.7 Audit Logs

Record important administrative operations:
- User account changes.
- Role changes.
- Credit adjustments.
- Program configuration changes.
- Property configuration changes.
- Workflow publication changes.
- Calculation cancellation.
- Calculation retry.
- Pricing changes.

---

## 6. Workflow Planning and Execution

This is the central integration capability of the application.

### 6.1 Calculation Request Processing

When a user submits a calculation:

1. Authenticate the user.
2. Verify calculation ownership and permissions.
3. Validate the uploaded or selected structure.
4. Validate the selected modeling program.
5. Validate requested properties.
6. Validate methods and parameters.
7. Resolve prerequisites.
8. Generate a workflow plan.
9. Detect compatible stages that can be shared.
10. Identify eligible reusable results.
11. Estimate resources and credits.
12. Check user limits and available credits.
13. Create a durable calculation submission record.
14. Construct the atomate2/jobflow workflow.
15. Submit it through the configured jobflow/SLURM integration.
16. Record workflow identifiers and scheduler job identifiers.
17. Monitor execution.
18. Retrieve and normalize results.
19. Update calculation status.
20. Settle or refund reserved credits according to the configured policy.

### 6.2 Workflow Construction

Implement a central workflow planner.

It should support multiple requested properties in one submission.

For example, if a user requests both band structure and DOS, shared prerequisite stages should be executed once when compatible.

The planner must construct a directed acyclic graph (DAG) representing the workflow.

Use atomate2 integrations where supported by the installed environment.

For programs without a suitable atomate2 integration, use a separate validated program adapter and jobflow workflow implementation.

Do not assume every modeling program supports every property through atomate2.

### 6.3 Program Adapter Interface

Create a consistent interface for computational program integrations.

An adapter should provide:
- Program identification.
- Supported properties.
- Supported methods.
- Parameter schema.
- Input validation.
- Input generation.
- Workflow construction.
- Resource estimation.
- Output parsing.
- Result normalization.
- Software and calculation provenance.

Each program must have its own implementation and parameter definitions.

### 6.4 Result Reuse

The workflow planner may reuse compatible completed calculation stages.

Reuse must consider:
- Exact structure and structural configuration.
- Program and version.
- Exchange-correlation functional.
- Pseudopotential or basis set.
- Hubbard U settings.
- Spin configuration.
- K-point mesh.
- Plane-wave cutoff or equivalent basis settings.
- Convergence criteria.
- Smearing settings.
- Relevant workflow parameters.
- Software and workflow versions.

Never reuse results solely because two structures have the same chemical formula.

### 6.5 Workflow Status

Maintain application-level workflow statuses:

- Draft.
- Submitted.
- Validating.
- Queued.
- Running.
- Partially completed.
- Completed.
- Failed.
- Cancellation requested.
- Cancelled.
- Recovery required.

Keep workflow status separate from scientific outcome.

Scientific outcome categories may include:
- Success.
- Partial success.
- Input error.
- Convergence error.
- Execution error.
- Out of memory.
- Walltime exceeded.
- Numerical instability.
- Missing dependency.
- Post-processing error.
- Unknown/internal error.

---

## 7. MongoDB Application Data Design

Use the existing MongoDB deployment.

Do not recreate atomate2/jobflow databases, collections, or GridFS buckets.

Before development, inspect the existing MongoDB configuration and document the collections and storage conventions that the application must integrate with.

Create only the application-specific collections that are needed and do not conflict with existing collections.

Possible application collections include:

- `app_users`
- `app_user_profiles`
- `app_calculations`
- `app_materials`
- `app_modeling_programs`
- `app_properties`
- `app_methods`
- `app_profiles`
- `app_workflow_references`
- `app_credit_accounts`
- `app_credit_ledger`
- `app_subscriptions`
- `app_payments`
- `app_notifications`
- `app_audit_logs`

These are proposed names, not mandatory names. Inspect the existing database before creating collections.

Store references to native atomate2/jobflow workflow records rather than duplicating those records.

Use GridFS for application file access through the existing storage configuration. Preserve existing atomate2 file references and metadata conventions.

Do not introduce PostgreSQL, SQLite, Redis, or another mandatory database or message broker.

---

## 8. REST API Design

Create versioned REST APIs using Django REST Framework.

### Authentication

- `POST /api/v1/auth/register/`
- `POST /api/v1/auth/login/`
- `POST /api/v1/auth/logout/`
- `POST /api/v1/auth/password-reset/`
- `GET /api/v1/auth/me/`

### Materials

- `POST /api/v1/materials/upload/`
- `GET /api/v1/materials/search/`
- `GET /api/v1/materials/`
- `GET /api/v1/materials/{material_id}/`
- `GET /api/v1/materials/{material_id}/structure/`

### Modeling Programs

- `GET /api/v1/modeling-programs/`
- `GET /api/v1/modeling-programs/{program_id}/`
- `GET /api/v1/modeling-programs/{program_id}/properties/`
- `GET /api/v1/modeling-programs/{program_id}/methods/`
- `GET /api/v1/modeling-programs/{program_id}/profiles/`
- `GET /api/v1/modeling-programs/{program_id}/parameters/{property_id}/`

### Calculation Submission

- `POST /api/v1/calculations/validate/`
- `POST /api/v1/calculations/estimate/`
- `POST /api/v1/calculations/plan/`
- `POST /api/v1/calculations/submit/`
- `GET /api/v1/calculations/`
- `GET /api/v1/calculations/{calculation_id}/`
- `POST /api/v1/calculations/{calculation_id}/cancel/`

### Results and Files

- `GET /api/v1/calculations/{calculation_id}/results/`
- `GET /api/v1/calculations/{calculation_id}/files/`
- `GET /api/v1/calculations/{calculation_id}/files/{file_id}/download/`
- `GET /api/v1/calculations/{calculation_id}/structures/`
- `GET /api/v1/calculations/{calculation_id}/bands/`
- `GET /api/v1/calculations/{calculation_id}/dos/`

### Credits and Subscriptions

- `GET /api/v1/credits/balance/`
- `GET /api/v1/credits/transactions/`
- `GET /api/v1/subscriptions/packages/`
- `POST /api/v1/payments/create/`
- `POST /api/v1/payments/webhook/`

### Administrator APIs

Provide protected APIs for:
- User management.
- Modeling program management.
- Property management.
- Method management.
- Profile management.
- Workflow management.
- Calculation management.
- Credit management.
- Pricing management.
- Audit logs.

---

## 9. Security and Reliability

Implement production-quality security.

Requirements:
- Authentication and role-based authorization.
- Strict user ownership checks.
- Admin-only administrative APIs.
- HTTPS deployment support.
- Secure password handling.
- CSRF protection where applicable.
- Secure session management.
- Input validation.
- Structure file validation.
- Safe file upload and download.
- Protection against path traversal.
- No arbitrary user shell commands.
- No unrestricted Python execution.
- Safe subprocess invocation in the workflow integration layer.
- Configurable resource and submission limits.
- MongoDB access restricted to backend services.
- GridFS authorization checks.
- Audit logging.
- API rate limiting.
- Secure secrets management.
- Backup and recovery procedures.

Treat all uploaded files and user-provided parameters as untrusted input.

### Submission reliability

The application must not assume that an HTTP request and a SLURM submission are one atomic operation.

Implement:
- Durable submission intent records.
- Idempotency keys.
- Submission state tracking.
- Retry-safe submission handling.
- Reconciliation for uncertain submission outcomes.
- Recovery for interrupted application processes.

Avoid duplicate SLURM jobs when an API request is repeated or a service restarts.

---

## 10. Application Configuration

Keep application configuration separate from source code.

Use environment variables or protected configuration files for:
- Django secret key.
- MongoDB connection settings.
- Existing GridFS bucket configuration.
- atomate2/jobflow integration settings.
- API configuration.
- Authentication settings.
- Payment provider credentials.
- Email settings.
- Application logging.
- Feature flags.

Do not hardcode passwords, database credentials, API tokens, or cluster-specific settings.

The application should support development, testing, and production configurations.

---

## 11. Recommended Project Structure

Organize the project into maintainable modules.

```text
materials_platform/
│
├── frontend/
│   ├── app.py
│   ├── layouts/
│   ├── pages/
│   ├── components/
│   ├── callbacks/
│   ├── assets/
│   └── api_client/
│
├── backend/
│   ├── manage.py
│   ├── config/
│   ├── apps/
│   │   ├── authentication/
│   │   ├── users/
│   │   ├── materials/
│   │   ├── modeling_programs/
│   │   ├── properties/
│   │   ├── calculations/
│   │   ├── workflow_management/
│   │   ├── results/
│   │   ├── credits/
│   │   ├── subscriptions/
│   │   └── administration/
│   │
│   └── common/
│
├── integrations/
│   ├── mongodb/
│   ├── gridfs/
│   ├── atomate2/
│   ├── jobflow/
│   ├── slurm/
│   └── materials_databases/
│
├── workflow_engine/
│   ├── planner/
│   ├── dag/
│   ├── registry/
│   ├── adapters/
│   │   ├── vasp/
│   │   ├── cp2k/
│   │   └── other_programs/
│   ├── execution/
│   ├── monitoring/
│   ├── recovery/
│   └── result_processing/
│
├── shared/
│   ├── schemas/
│   ├── enums/
│   └── utilities/
│
├── tests/
│   ├── frontend/
│   ├── backend/
│   ├── integrations/
│   └── workflows/
│
├── docs/
│
├── .env.example
├── requirements.txt
└── README.md
```

Adjust the structure as needed, but preserve clear separation between the frontend, backend, workflow engine, and external integrations.

---

## 12. Development Strategy

Develop the application incrementally.

### Phase 1: Application Foundation

- Create the project structure.
- Implement Django REST backend.
- Implement Dash frontend.
- Implement authentication.
- Connect to existing MongoDB.
- Create application-specific repository and service layers.
- Implement basic dashboard.

### Phase 2: Materials and Calculation Submission

- Implement structure upload.
- Implement structure preview.
- Implement modeling program registry.
- Implement property registry.
- Implement methods and profiles.
- Implement parameter schemas.
- Implement calculation validation.
- Implement calculation estimation.

### Phase 3: Workflow Integration

- Implement workflow planner.
- Implement DAG construction.
- Implement program adapter interface.
- Integrate an existing atomate2/jobflow workflow.
- Implement SLURM submission integration.
- Implement calculation status tracking.
- Implement cancellation and recovery.

### Phase 4: Results and Visualization

- Implement result retrieval.
- Implement result normalization.
- Implement calculation detail pages.
- Implement file browser.
- Implement structure visualization.
- Implement Plotly result visualization.

### Phase 5: Credits and Subscriptions

- Implement credit accounts.
- Implement credit ledger.
- Implement reservation and settlement.
- Implement subscription packages.
- Integrate payment provider.

### Phase 6: Administration

- Implement program administration.
- Implement property administration.
- Implement method and profile administration.
- Implement workflow administration.
- Implement user management.
- Implement credit and pricing management.
- Implement audit logs.

### Phase 7: Testing and Production Readiness

- Unit tests.
- API tests.
- Workflow integration tests.
- Authorization tests.
- Submission idempotency tests.
- Failure and recovery tests.
- File access security tests.
- Load and concurrency tests.
- Production deployment documentation.

---

## 13. Instructions for Claude AI / Cursor

Act as a senior scientific software architect and full-stack Python developer with experience in computational materials science, Django, Dash, atomate2, jobflow, and SLURM integration.

Follow these instructions throughout development:

1. Build the web application only. Do not implement MongoDB, atomate2, jobflow, VASP, CP2K, or HPC installation procedures.
2. Treat these systems as externally installed and configured dependencies.
3. Inspect the existing Python environment and installed package versions before implementing integrations.
4. Inspect the existing atomate2/jobflow configuration and MongoDB storage conventions before accessing their data.
5. Reuse existing atomate2/jobflow collections and existing GridFS storage.
6. Never drop, clear, recreate, or overwrite existing scientific workflow data.
7. Do not introduce PostgreSQL, SQLite, Redis, or another required database or message broker.
8. Keep Dash, Django, workflow planning, and program integrations logically separate.
9. Use Django REST APIs as the only interface between Dash and backend application services.
10. Use PyMongo for MongoDB application persistence.
11. Use atomate2 integrations only when the installed implementation actually supports the requested workflow.
12. Do not invent unsupported properties, methods, or workflow implementations.
13. Keep program-specific parameter schemas separate.
14. Implement validation on the backend, not only in the frontend.
15. Build workflows through a central workflow planner.
16. Share compatible prerequisite stages across multi-property requests.
17. Track application calculation IDs separately from native workflow IDs and SLURM job IDs.
18. Implement durable submission tracking, idempotency, and recovery.
19. Never expose arbitrary shell execution or Python code execution to users.
20. Use version-controlled Python modules for workflow implementation code.
21. Implement role-based authorization for every protected endpoint.
22. Write tests for every major application component.
23. Document assumptions and integration contracts.
24. Build incrementally and keep the application runnable after each development phase.

Before implementing each integration, inspect the installed API and confirm its actual behavior. Do not assume that APIs or examples from another atomate2/jobflow version are compatible.

The final application should provide a professional, reliable, extensible web interface through which materials scientists can submit and manage computational materials modeling calculations on an existing HPC cluster without needing direct command-line access.