# Using the platform

This guide walks through the web site from first login to downloading results. The platform runs DFT and
molecular-dynamics calculations on the institute's HPC cluster for you: you choose a structure, a program, the
properties you want and how accurate they must be. The platform writes the input files, plans the workflow,
estimates its cost, queues it on the cluster, watches it, and analyzes the output.

## 1. Accounts and roles

- **Register** on the start page with your name, institution and a password. A new account is a *researcher*
  account.
- **Researchers** can do everything below. Their calculations wait for an administrator's approval before they
  are queued (the calculation shows *Awaiting approval*).
- **Experts** submit without approval. Researchers can share calculations with them and ask them for advice.
- **Administrators** manage users, the catalog of programs and properties, policies and the cluster. They can
  also run properties that are not validated yet, as *test calculations*.

Your role is shown at the top right. You can change your name, institution and password on the **Account**
page.

## 2. The workspace

The menu on the left is a narrow icon rail on a desktop; point at it to open it. On a phone or a narrow window
it sits behind the **Menu** button.

| Page | What it is for |
|---|---|
| **Dashboard** | Counts of your calculations by status, recent calculations, notifications and the cluster load: cores allocated, CPU load and RAM in use. |
| **Projects** | Folders for calculations. Every calculation goes into a project (*Default project* unless you choose another one). |
| **Submit** | Start a calculation (section 3). |
| **My jobs** | All your calculations with filters by status and project. You can cancel or retry from the list. |
| **Batches** | The same calculation run on many structures at once (section 4). |
| **Results** | Search every calculation you can see by formula, elements, program, property, date or owner. Select rows and export them as JSON, CIF or CSV. |
| **Workflows** | Custom workflows: your own input files for QE or VASP steps, versioned and shareable. |
| **Python Lab** | Jupyter-style notebooks in the browser, with pymatgen and your results available. |
| **Tools** | A structure editor (composition, supercells, defects, export) and a plotter for band structures, DOS and phonons from stored results or uploaded JSON. |
| **Messages** | Conversations with experts and administrators. *Ask an expert* on a calculation page starts one about that calculation. |
| **Cluster** | Read-only view of the cluster: nodes, CPUs in use, running and pending jobs. |

## 3. Submitting a calculation

The **Submit** page has seven numbered steps. Each step unlocks the next.

1. **Select a material.** Upload a structure file (CIF, POSCAR or CONTCAR) or pick one you uploaded before. The
   page shows the structure in 3D with its formula, number of atoms and symmetry. If the institute's materials
   database is connected, you can also import structures by their database ID.
2. **Select a modeling program.** Cards show the programs installed on the cluster, for example Quantum
   ESPRESSO, ABINIT, CP2K, VASP, FHI-aims, ML force fields and LAMMPS. See [DFT basics](dft-theory.md) for how to
   choose.
3. **Select properties.** Tick one or more properties, such as static energy, band structure, DOS, phonons or
   elastic constants. Properties that share a stage share it: band structure and DOS together run the
   relaxation and the SCF calculation only once.
4. **Select a method.** The exchange-correlation functional and pseudopotential family (for example PBE, PBEsol,
   or a hybrid such as HSE06 where the program supports it). Only methods that support all the selected
   properties are listed.
5. **Select a profile.** *Quick* is for screening and testing, *Standard* is a good default, *Accurate* and
   *High accuracy* tighten convergence and are more expensive. Choose *Custom* to change single parameters.
6. **Parameters.** With *Custom*, every parameter of the selected properties is shown with its unit, allowed
   range, default and a short explanation. Advanced parameters are folded away. The
   [parameter reference](parameters/README.md) lists them all.
7. **Preview, review and submit.**
   - **Preview workflow and estimate** validates the request and draws the workflow: every stage, and which
     stages feed which.
   - It also shows the estimate per stage: core-hours, memory per job, walltime, and what the numbers are
     *based on*. That is either a number of measured jobs or the catalog's defaults (section 6).
   - Warnings appear here too. For example, a property that is not validated yet, or a structure too large for
     the chosen settings.
   - If a job in the same project already finished the same geometry optimization (same structure,
     program, method and settings), the preview asks whether to reuse it. **Yes** starts the new job
     from that job's optimized structure and skips the optimization, which lowers the estimate;
     **No** optimizes again. Submission waits for your answer. The job page then says which job the
     geometry came from.
   - **Submit calculation** queues it. Submitting twice by accident is harmless: the second click returns the
     same calculation.

If a request cannot run (for example it would need more than the cluster's walltime limit), the preview says
why and what to change: looser settings or a smaller structure.

## 4. Batches

Use a batch to run one configuration on many structures, for example the band gap of 50 candidate compounds.

1. In step 1 of the Submit page, open **Batch**. Drop several files or a ZIP archive, or paste database IDs, and
   press **Add to batch**.
2. Configure the program, properties, method and profile as for a single calculation. Preview it on one
   structure.
3. Press **Submit as a batch**. The **Batches** page shows the progress of every child calculation. You can
   cancel the batch or retry its failed children.

## 5. Following a calculation

Click a calculation ID anywhere to open its page. The **Overview** tab shows:

- **Status**, which goes from *Awaiting approval* to *Queued*, *Running*, and then *Completed*, *Failed* or
  *Cancelled*. The page refreshes by itself while the calculation runs.
- **Calculation** and **Execution**: the request, the parameters actually used, the workflow ID, the Slurm job
  IDs and the times.
- **Workflow and Stages**: the graph and the state of every job.
- **Resources**: the estimate per stage next to what each job really used (elapsed time, cores, core-hours, CPU
  efficiency and peak memory).
- **History** and **Share with experts**.

When something fails, a readable explanation appears at the top: what went wrong and whether retrying can help.

- **Retry** resubmits only the failed jobs. A job that ran out of walltime is given twice its time limit, up to
  the cluster's maximum.
- **Cancel** stops a queued or running calculation. Input errors cannot be fixed by retrying: correct the
  parameters and submit a new calculation.

## 6. Cost, credits and resource estimates

The platform estimates the resources every stage needs before you submit. The estimates are **not
theoretical**. Every job measures the CPU time and peak memory it used inside its Slurm allocation, and the
platform fits these measurements per program and stage. It uses the number of atoms, k-points, cutoff, spin
polarization and calculations per stage. So the estimate for your Si band structure comes from the Si (and
other) band structures that already ran on this cluster.

- **Based on: N measured jobs**: fitted to real jobs. The walltime requested from Slurm includes a safety margin
  above the fitted value.
- **Based on: default**: nothing comparable has run yet, so the catalog's default numbers are used. These
  become measured estimates automatically as calculations finish.

*Credits* are the estimated core-hours weighted by the method's relative cost. They let the institute share the
cluster fairly; administrators can set limits per user.

## 7. Results

The **Results** tab of a calculation shows what the platform extracted from the output:

- energies, forces and stress
- band structure plots with the band gap (direct or indirect), and DOS and projected DOS
- phonon dispersion and thermodynamic functions
- elastic tensor and moduli
- equation of state, and so on

All of these are interactive Plotly charts. The **Files** tab shows the input and output files as a tree
(stage, then job, then the folders of the job's run directory) for download, so you can check exactly what was
run. Folders open with a click; when you filter by type or name, every folder opens so the matches are visible.
Once a calculation has finished, its owner (or an administrator) can remove a file with the 🗑 button next to
it, or a folder of a job's run directory (for example `out/pwscf.save`) with everything in it. You are
asked to confirm, and it is deleted from the run directory for good. Stage and job folders themselves cannot be
removed. **Export** on the calculation, or in the Results browser,
gives JSON, CIF and CSV.

## 8. Sharing and asking for help

- **Share with experts** on a calculation page gives an expert read access to it and its results.
- **Ask an expert** opens a conversation about the calculation in **Messages**. The badge in the top bar counts
  unread messages.
- Notifications (for example *calculation completed* or *approval granted*) appear on the dashboard. New ones
  also pop up as a toast while the dashboard is open, and **View all** lists every notification, a page at a
  time, with **Mark all as read**.

## 9. Good practice

- Start with the **Quick** profile on a small cell to check that the workflow does what you expect. Then use
  **Standard** or better for the numbers you report.
- Converge the important parameters for your system (cutoff, k-point spacing, smearing): run the same property
  with *Custom* at two or three values and compare. See [DFT basics](dft-theory.md#convergence).
- Use the primitive cell unless the property needs a supercell. Cost grows roughly with the cube of the number
  of atoms.
- Magnetic materials need spin polarization. Metals need smearing and denser k-meshes than insulators.
- Keep related calculations in one project, and note the method and profile when you compare numbers: results
  from different functionals or pseudopotentials are not directly comparable.
