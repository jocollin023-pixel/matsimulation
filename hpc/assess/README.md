# Read-only infrastructure assessment

| Script | Run on | As |
|---|---|---|
| `assess_cluster.py` | head/login node | a normal user |
| `assess_node.sh` | a compute node, started by `assess_cluster.py --with-srun` (one 2-minute job) | the same user |
| `assess_pypi_host.py` (+ `../../jupyter/pypi_index/mpp_simple_index.py`) | private PyPI host | the account running `http.server` |

They change nothing and never print secrets. Usage, the questionnaire and what to send back:
[docs/project overview/infrastructure-assessment.md](../../docs/project%20overview/infrastructure-assessment.md). Tests: `tests/tools/test_assess.py`.
