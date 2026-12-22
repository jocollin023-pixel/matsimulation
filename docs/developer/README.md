# Developer documentation

For people who maintain, deploy or extend the Materials Modeling Platform. User documentation
(how to use the site, DFT background, input parameters) is in [docs/user/](../user/).

The site serves the user documentation as HTML at `/docs/` (public, linked from the homepage
header, the landing page and the sidebar). The pages in `frontend/static/docs/` are generated
from the Markdown, so regenerate them after editing `docs/user/` (a frontend test fails if they
are out of date):

```bash
python3 scripts/dev/gen_user_docs_html.py            # rewrite frontend/static/docs/
python3 scripts/dev/gen_user_docs_html.py --check    # fail if out of date (CI)
```

Read them in this order:

1. **[Architecture: how the code works](../project%20overview/architecture.md)**
   - the layers and their import rules
   - where things are
   - the life of a calculation from upload to results, with the file behind each step
   - what is stored where, and how statuses are derived
   - how to add a property, a program or an endpoint
2. **[Code reference](code-reference.md)**: every source file with its module documentation and
   public functions and classes. It is generated from the code, so regenerate it after changing
   docstrings:

   ```bash
   python3 scripts/dev/gen_code_reference.py           # rewrite
   python3 scripts/dev/gen_code_reference.py --check   # fail if out of date (CI)
   ```
3. **[Resource estimation](resource-estimation.md)**: how jobs measure their CPU time and memory
   (cgroup probe), how the measurements are stored, how core-hours, memory and walltime are fitted
   from them, and how a walltime kill is retried with a longer limit.
4. **[Production operations](production-operations.md)**:
   - the services and their configuration
   - gunicorn and nginx tuning
   - routine commands, updating the code
   - known site issues
   - secrets

## Reference documents

| Topic | Document |
|---|---|
| Deployment variables (every site decision) | [deployment-variables.md](../project%20overview/deployment-variables.md) |
| Contracts with the cluster, the materials database and JupyterHub | [integration-contracts.md](../project%20overview/integration-contracts.md) |
| Adding a backend service | [adding-a-service.md](../project%20overview/adding-a-service.md) |
| Programs, data folder, building the codes | [programs-and-data.md](../programs-and-data.md) |
| Connecting to the HPC cluster | [hpc-connection.md](../hpc-connection.md), [HPC-environment.md](../../HPC-environment.md) |
| Single node and cluster setup | [setup-single-node.md](../setup-single-node.md), [setup-cluster.md](../setup-cluster.md) |
| Slurm | [slurm-head-node.md](../slurm-head-node.md), [slurm-client-node.md](../slurm-client-node.md) |
| Property engines per program | [docs/modeling program/](../modeling%20program/) |
| Python Lab (JupyterLab) operations | [lab-operations.md](../project%20overview/lab-operations.md) |

## Code style

Formatting is Black at 88 columns (`pyproject.toml`); ruff checks the rest (`ruff.toml`, same
line length). Run both before committing:

```bash
black . && ruff check .
# the host scripts that must run on Python 3.8 are excluded above; format them with
black --target-version py38 hpc/ jupyter/pypi_index/ scripts/deploy/publish_to_private_pypi.py
```

Dash pages and views follow a few conventions, so a component tree reads top to bottom:

- **Data first, then UI.** Options, labels, rows and figures are computed into named variables;
  the component tree is built from them, with no logic inside it.
- **Named parts.** A card, toolbar, filter row or table row that has more than a few children
  is its own small function (`_filters_card()`, `_package_row(package, ...)`), and the page
  function assembles them.
- **One component per line**, with trailing commas; no deeply nested inline comprehensions.
- **IDs never change** in a refactor: callbacks and tests depend on them.

To check that a layout refactor changed nothing visible, render the component before and after
(`json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)`) and compare the output.

## Tests

```bash
# backend (MongoDB is replaced by mongomock; needs a .env-free environment, APP_ENV=testing)
pytest tests/backend
# frontend and tools
pytest tests/frontend tests/tools
# real calculations on the cluster (uses cluster time; administrator account): tests/real/ or
python backend/manage.py run_workflow_tests --user <admin>
```

Saved results of real workflow tests (inputs, outputs, analyzed results, measured usage) are in
[examples/workflow-tests/](../../examples/workflow-tests/).
