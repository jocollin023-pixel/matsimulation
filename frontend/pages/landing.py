"""Public landing page at ``/`` for visitors who are not logged in (design: Landing page.png).

The copy follows what the platform really does: upload or import a structure, choose a
program and properties, run atomate2 workflows on the cluster through jobflow-remote, and
explore electronic and phonon results; plus custom workflows, batches and the Tools page.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

STEPS = [
    ("01", "Bring your material", "Upload a CIF or POSCAR, import it from the materials database by ID, or "
                                  "build one in the structure editor.", ["CIF", "POSCAR", "Database ID"],
     "Input / crystal structure"),
    ("02", "Define. Submit. Compute.", "Choose a program, properties, method and profile. atomate2 builds the "
                                       "workflow and jobflow-remote runs it on your SLURM cluster.",
     ["VASP", "Quantum ESPRESSO", "CP2K", "ABINIT", "FHI-aims", "ML force fields"], "Execution / your cluster"),
    ("03", "See the science", "Explore band structures, densities of states, phonons, elastic tensors and "
                              "equations of state, then export JSON, CIF or CSV.", ["Electronic", "Phonon", "Elastic"],
     "Output / interactive results"),
]
TOOLS = [
    ("Batches", "Many structures, one setup.", "Run the same calculation over a folder of structures and follow "
                                               "every child job from one page."),
    ("Custom workflows", "Your inputs, wired together.", "Hand-edit pw.x or VASP inputs, pass structures and "
                                                         "charge densities between steps, save versions."),
    ("Experts & approval", "Science with a second pair of eyes.", "Share calculations with experts, message them, "
                                                                  "and let administrators approve cluster time."),
]
FAQ = [
    ("What can I calculate?", "Relaxations, static energies, band structures, densities of states, phonons, elastic "
                              "tensors, equations of state and dielectric properties, depending on the program."),
    ("Can I use my own material?", "Yes: upload a CIF or POSCAR, import one by its database ID, or edit a structure "
                                   "(substitutions, supercells, defects) in the Tools page."),
    ("Where do my calculations run?", "On your HPC cluster: jobflow-remote submits the jobs to SLURM and the "
                                      "platform follows them from queued to completed."),
    ("Who approves cluster time?", "Researchers' calculations wait for an administrator's approval; experts and "
                                   "administrators submit directly."),
]


def layout():
    return html.Div([
        html.Section([
            html.Div([
                html.Div("A workspace for computational materials science", className="msp-eyebrow"),
                html.H1(["From atomic structure ", html.Br(), html.Em("to material insight.")]),
                html.Div([
                    dcc.Link(dbc.Button("Start a calculation ↗", color="primary"), href="/register"),
                    dcc.Link(dbc.Button("Log in", color="outline-secondary"), href="/login"),
                    html.Span("Your materials. Your cluster. One connected workflow.", className="small text-muted"),
                ], className="d-flex flex-wrap align-items-center gap-3"),
            ]),
            html.Div([
                html.P(["First-principles calculations.", html.Br(), "Without the friction."], className="tag mb-2"),
                html.P("Turn your materials into reproducible workflows, run them on HPC, and explore the physics "
                       "behind every result.", className="text-muted mb-0"),
            ]),
        ], className="msp-hero"),

        html.Section([
            dbc.Row([
                dbc.Col([html.Div("Built on an open scientific ecosystem", className="msp-eyebrow"),
                         html.P("Trusted building blocks. Connected in one place.", className="text-muted mb-0")],
                        md=6),
                dbc.Col(html.Div([html.Div([html.Div(name, className="name"),
                                            html.Div(role, className="msp-eyebrow mt-1 mb-0")])
                                  for name, role in (("atomate2", "Workflow generation"),
                                                     ("jobflow-remote", "Remote HPC execution"),
                                                     ("pymatgen", "Structures & analysis"))],
                                 className="msp-ecosystem"), md=6),
            ], className="align-items-center"),
        ], className="msp-section"),

        html.Section([
            html.Div("01 / The workflow", className="msp-eyebrow"),
            html.H2("Less orchestration. More discovery."),
            html.P("A clear path from the material you have to the properties you need.", className="text-muted mb-4"),
            dbc.Row([dbc.Col(html.Div([
                html.Div(num, className="num"), html.H4(title), html.P(text, className="text-muted"),
                html.Div([html.Span(c, className="msp-chip") for c in chips]),
                html.Div(foot, className="msp-eyebrow mt-3 text-muted"),
            ], className="msp-step"), md=4, className="mb-4") for num, title, text, chips, foot in STEPS]),
        ], className="msp-section"),

        html.Section([
            html.Div("02 / Made for the way you research", className="msp-eyebrow"),
            html.H2("The right tools, at every scale."),
            html.P("From a single crystal to your next computational study.", className="text-muted mb-4"),
            dbc.Row([dbc.Col(dbc.Card(dbc.CardBody([
                html.Div(name, className="msp-eyebrow on-ink" if i == 2 else "msp-eyebrow"),
                html.H4(title, className="mt-3"), html.P(text, className="text-muted mb-0")]),
                className="h-100 msp-ink" if i == 2 else "h-100"), md=4, className="mb-3")
                for i, (name, title, text) in enumerate(TOOLS)]),
        ], className="msp-section"),

        html.Section(dbc.Row([
            dbc.Col([html.Div("A few things to know", className="msp-eyebrow"), html.H2("Before you press run."),
                     html.P("A little context for your next calculation.", className="text-muted")], md=5),
            dbc.Col([html.Div([html.H5(q), html.P(a, className="text-muted mb-0")], className="msp-faq")
                     for q, a in FAQ], md=7),
        ]), className="msp-section"),

        html.Section(html.Div([
            html.Div("Your next discovery starts with a structure.", className="msp-eyebrow text-white-50"),
            html.Div([html.H2("Put your material to the test.", className="mb-0"),
                      dcc.Link(dbc.Button("Create an account ↗", color="light"), href="/register")],
                     className="d-flex justify-content-between align-items-center flex-wrap gap-3"),
        ], className="p-4 p-md-5"), className="msp-band-accent rounded mt-4"),
    ])
