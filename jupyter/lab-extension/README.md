# mpp-jupyterlab

The materials platform's JupyterLab 4 extension: MPP Light/Dark themes and logo, a scientific sidebar, a
"Materials Platform" launcher category and the panels Projects, Package Manager, Materials Studio,
HPC Monitor, Simulation Center and Results Explorer, plus the server extension behind them (`/mpp/api/`).
JupyterLab's own notebook editor, terminal, file browser and kernels are unchanged.

Build (Node 18+; needs the npm registry or a mirror) and install:

```bash
pip install "jupyterlab>=4.4,<5" build hatch-jupyter-builder
jlpm install && jlpm build:prod
python -m build --wheel          # -> dist/mpp_jupyterlab-<version>-py3-none-any.whl
pip install dist/mpp_jupyterlab-*.whl
jupyter labextension list && jupyter server extension list
```

Documentation: [docs/project overview/jupyterlab-extensions.md](../../docs/project%20overview/jupyterlab-extensions.md). Tests: `tests/jupyter/`.
