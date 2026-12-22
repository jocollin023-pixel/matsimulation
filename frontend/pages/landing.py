"""Public landing page at ``/`` for visitors who are not logged in (design: Landing
page.png).

The copy follows what the platform really does: upload or import a structure, choose a
program and properties, run atomate2 workflows on the cluster through jobflow-remote,
and explore electronic and phonon results; plus custom workflows, batches and the Tools
page.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components import landing_figures as fig
from frontend.components.submission import PROPERTY_GROUPS
from frontend.user_docs import DOCS_URL

STEPS = [
    (
        "01",
        "Bring your material",
        (
            "Upload a CIF or POSCAR, import it from the materials database by ID, or "
            "build one in the structure editor."
        ),
        ["CIF", "POSCAR", "Database ID"],
        "Input / crystal structure",
    ),
    (
        "02",
        "Define. Submit. Compute.",
        (
            "Choose a program, properties, method and profile. atomate2 builds the "
            "workflow and jobflow-remote runs it on your SLURM cluster."
        ),
        ["VASP", "Quantum ESPRESSO", "CP2K", "ABINIT", "FHI-aims", "ML force fields"],
        "Execution / your cluster",
    ),
    (
        "03",
        "See the science",
        (
            "Explore band structures, densities of states, phonons, elastic tensors and"
            " equations of state, then export JSON, CIF or CSV."
        ),
        ["Electronic", "Phonon", "Elastic"],
        "Output / interactive results",
    ),
]
# (name, role, project page, logo for light / dark theme). Logos: assets/logos (sources
# and licenses in its README); atomate2 publishes no logo, so its name is set as a
# wordmark.
ECOSYSTEM = [
    (
        "atomate2",
        "Workflow generation",
        "https://github.com/materialsproject/atomate2",
        None,
    ),
    (
        "jobflow-remote",
        "Remote HPC execution",
        "https://github.com/Matgenix/jobflow-remote",
        ("jobflow-remote.svg", "jobflow-remote.svg"),
    ),
    (
        "pymatgen",
        "Structures & analysis",
        "https://pymatgen.org",
        ("pymatgen.svg", "pymatgen-white.svg"),
    ),
]
JOBS = ["Relax structure", "Static calculation", "Band structure"]
# (eyebrow, title, lead, text, image, image credit). Images from design/
# (assets/figures, see the READMEs there).
SCALES = [
    (
        "Band structure",
        "Electronic structure",
        "Look beyond the crystal.",
        (
            "Calculate electronic band structures and densities of states, and see the"
            " states that shape your material's behaviour."
        ),
        "/assets/figures/categories/electronic.jpg",
        None,
    ),
    (
        "Phonon dispersion",
        "Lattice dynamics",
        "Understand how atoms move.",
        (
            "Compute phonon dispersions, force constants and vibrational properties of"
            " your material."
        ),
        "/assets/figures/categories/vibrational.jpg",
        None,
    ),
    (
        "HPC execution",
        "Connected compute",
        "Your cluster, in the loop.",
        (
            "Submit workflows through jobflow-remote and follow every calculation from"
            " queued to complete."
        ),
        "/assets/figures/landing/hpc.jpg",
        "Image: HPCwire",
    ),
]
TOOLS = [
    (
        "Batches",
        "Many structures, one setup.",
        (
            "Run the same calculation over a folder of structures and follow "
            "every child job from one page."
        ),
    ),
    (
        "Custom workflows",
        "Your inputs, wired together.",
        (
            "Hand-edit pw.x or VASP inputs, pass structures and "
            "charge densities between steps, save versions."
        ),
    ),
    (
        "Experts & approval",
        "Science with a second pair of eyes.",
        (
            "Share calculations with experts, message them, "
            "and let administrators approve cluster time."
        ),
    ),
]
FAQ = [
    (
        "What can I calculate?",
        (
            "Relaxations, static energies, band structures, densities of states,"
            " phonons, elastic tensors, equations of state and dielectric properties,"
            " depending on the program."
        ),
    ),
    (
        "Can I use my own material?",
        (
            "Yes: upload a CIF or POSCAR, import one by its database ID, or edit a"
            " structure (substitutions, supercells, defects) in the Tools page."
        ),
    ),
    (
        "Where do my calculations run?",
        (
            "On your HPC cluster: jobflow-remote submits the jobs to SLURM and the "
            "platform follows them from queued to completed."
        ),
    ),
    (
        "Who approves cluster time?",
        (
            "Researchers' calculations wait for an administrator's approval; experts"
            " and administrators submit directly."
        ),
    ),
]


def layout(**_):
    """The landing page for everyone; a logged-in user's buttons lead into the app
    instead of to sign-up."""
    member = auth_session.is_logged_in()
    start = "/submit" if member else "/register"
    results_href = "/results" if member else "/register"

    preview_band = html.Div(
        _workspace_preview(),
        className="msp-band msp-band-white msp-band-preview",
    )
    results_band = html.Div(
        _results_section(results_href),
        className="msp-band msp-band-slate msp-band-pad",
    )
    return html.Div(
        [
            _hero(member, start),
            preview_band,
            _ecosystem_section(),
            _workflow_section(),
            _properties_section(start),
            _tools_section(),
            results_band,
            _faq_section(),
            _call_to_action(member, start),
        ],
        className="msp-landing-page",
    )


# --- page sections ----------------------------------------------------------------


def _hero(member: bool, start: str) -> html.Section:
    # animated background (assets/30-hero-anim.js draws atoms and bonds on the canvas)
    background = html.Div(
        [
            html.Div(className="msp-hero-glow g1"),
            html.Div(className="msp-hero-glow g2"),
            html.Canvas(className="msp-hero-canvas"),
        ],
        className="msp-hero-anim",
        **{"aria-hidden": "true"},
    )

    start_button = dcc.Link(
        dbc.Button("Start a calculation ↗", color="primary"),
        href=start,
    )
    account_button = dcc.Link(
        dbc.Button(
            "Workspace" if member else "Log in",
            color="outline-secondary",
        ),
        href="/dashboard" if member else "/login",
    )
    guide_button = html.A(
        dbc.Button("Read the user guide", color="link"),
        href=DOCS_URL,
    )
    actions = html.Div(
        [
            start_button,
            account_button,
            guide_button,
            html.Span(
                "Your materials. Your cluster. One connected workflow.",
                className="small text-muted",
            ),
        ],
        className="d-flex flex-wrap align-items-center gap-3",
    )
    headline = html.Div(
        [
            html.Div(
                "A workspace for computational materials science",
                className="msp-eyebrow",
            ),
            html.H1(
                [
                    "From atomic structure ",
                    html.Br(),
                    html.Em("to material insight."),
                ]
            ),
            actions,
        ]
    )

    tagline = html.Div(
        [
            html.P(
                [
                    "First-principles calculations.",
                    html.Br(),
                    "Without the friction.",
                ],
                className="tag mb-2",
            ),
            html.P(
                "Turn your materials into reproducible workflows, run them on HPC, and"
                " explore the physics behind every result.",
                className="text-muted mb-0",
            ),
        ]
    )
    return html.Section([background, headline, tagline], className="msp-hero")


def _ecosystem_section() -> html.Section:
    intro = dbc.Col(
        [
            html.Div("Built on an open scientific ecosystem", className="msp-eyebrow"),
            html.P(
                "Trusted building blocks. Connected in one place.",
                className="text-muted mb-0",
            ),
        ],
        md=5,
    )
    logos = [_ecosystem_item(*item) for item in ECOSYSTEM]
    logo_strip = dbc.Col(
        html.Div(logos, className="msp-ecosystem"),
        md=7,
    )
    return html.Section(
        [
            dbc.Row([intro, logo_strip], className="align-items-center"),
        ],
        className="msp-section msp-band msp-band-sky",
    )


def _workflow_section() -> html.Section:
    step_columns = [_step_card(*step) for step in STEPS]
    return html.Section(
        [
            html.Div("01 / The workflow", className="msp-eyebrow"),
            html.H2("Less orchestration. More discovery."),
            html.P(
                "A clear path from the material you have to the properties you need.",
                className="text-muted mb-4",
            ),
            dbc.Row(step_columns),
        ],
        className="msp-section msp-band msp-band-cool",
    )


def _properties_section(start: str) -> html.Section:
    tile_columns = []
    for key, title in PROPERTY_GROUPS:
        if key == "other":
            continue
        tile = _property_tile(key, title, start)
        tile_columns.append(dbc.Col(tile, sm=6, lg=3, className="mb-3"))

    return html.Section(
        [
            html.Div("02 / What you can calculate", className="msp-eyebrow"),
            html.H2("Every property, one submission."),
            html.P(
                "Pick a material and tick the properties you need: shared stages run"
                " once.",
                className="text-muted mb-4",
            ),
            dbc.Row(tile_columns, className="g-3"),
        ],
        className="msp-section msp-band msp-band-white",
    )


def _tools_section() -> html.Section:
    scale_columns = [
        dbc.Col(_scale_card(index, *item), md=4, className="mb-3")
        for index, item in enumerate(SCALES)
    ]
    tool_columns = [_tool_card(index, *item) for index, item in enumerate(TOOLS)]
    return html.Section(
        [
            html.Div("03 / Made for the way you research", className="msp-eyebrow"),
            html.H2("The right tools, at every scale."),
            html.P(
                "From a single crystal to your next computational study.",
                className="text-muted mb-4",
            ),
            dbc.Row(scale_columns),
            dbc.Row(tool_columns),
        ],
        className="msp-section msp-band msp-band-mist",
    )


def _faq_section() -> html.Section:
    intro = dbc.Col(
        [
            html.Div("A few things to know", className="msp-eyebrow"),
            html.H2("Before you press run."),
            html.P(
                "A little context for your next calculation.",
                className="text-muted",
            ),
        ],
        md=5,
    )
    answers = dbc.Col(
        [_faq_item(question, answer) for question, answer in FAQ],
        md=7,
    )
    return html.Section(
        dbc.Row([intro, answers]),
        className="msp-section msp-band msp-band-white",
    )


def _call_to_action(member: bool, start: str) -> html.Div:
    button_label = "Start a calculation ↗" if member else "Create an account ↗"
    button = dcc.Link(
        dbc.Button(button_label, color="light"),
        href=start,
    )
    banner = html.Div(
        [
            html.Div(
                "Your next discovery starts with a structure.",
                className="msp-eyebrow text-white-50",
            ),
            html.Div(
                [
                    html.H2("Put your material to the test.", className="mb-0"),
                    button,
                ],
                className=(
                    "d-flex justify-content-between align-items-center flex-wrap gap-3"
                ),
            ),
        ],
        className="p-4 p-md-5",
    )
    return html.Div(
        html.Section(banner, className="msp-band-accent rounded"),
        className="msp-band msp-band-indigo msp-band-pad",
    )


# --- section items ----------------------------------------------------------------


def _step_card(
    number: str,
    title: str,
    text: str,
    chips: list[str],
    footer: str,
) -> dbc.Col:
    chip_spans = [html.Span(chip, className="msp-chip") for chip in chips]
    step = html.Div(
        [
            html.Div(number, className="num"),
            html.H4(title),
            html.P(text, className="text-muted"),
            html.Div(chip_spans),
            html.Div(footer, className="msp-eyebrow mt-3 text-muted"),
        ],
        className="msp-step",
    )
    return dbc.Col(step, md=4, className="mb-4")


def _tool_card(index: int, name: str, title: str, text: str) -> dbc.Col:
    ink = index == 2
    body = dbc.CardBody(
        [
            html.Div(name, className="msp-eyebrow on-ink" if ink else "msp-eyebrow"),
            html.H4(title, className="mt-3"),
            html.P(text, className="text-muted mb-0"),
        ]
    )
    card = dbc.Card(body, className="h-100 msp-ink" if ink else "h-100")
    return dbc.Col(card, md=4, className="mb-3")


def _faq_item(question: str, answer: str) -> html.Div:
    return html.Div(
        [
            html.H5(question),
            html.P(answer, className="text-muted mb-0"),
        ],
        className="msp-faq",
    )


def _ecosystem_item(
    name: str, role: str, url: str, logos: tuple[str, str] | None
) -> html.A:
    if logos:
        light, dark = logos
        mark = [
            html.Img(
                src=f"/assets/logos/{light}", alt=name, className="logo logo-light"
            ),
            html.Img(
                src=f"/assets/logos/{dark}",
                alt="",
                className="logo logo-dark",
                **{"aria-hidden": "true"},
            ),
        ]
    else:
        mark = [html.Span(name, className="name")]
    return html.A(
        [
            html.Div(mark, className="eco-mark"),
            html.Div(role, className="msp-eyebrow mt-2 mb-0"),
        ],
        href=url,
        target="_blank",
        rel="noopener noreferrer",
        title=name,
        className="msp-eco-item",
    )


# --- figures (design: Landing page.png) -----------------------------------------------


def _workspace_preview() -> html.Div:
    """The example workspace under the hero: a finished Si band-structure
    calculation."""
    top_bar = html.Div(
        [
            html.Span(
                "Workspace / Silicon study / Si band structure",
                className="small text-muted",
            ),
            html.Span("Example workspace", className="msp-eyebrow mb-0"),
        ],
        className="msp-mock-top",
    )
    title_row = html.Div(
        [
            html.Div(
                [
                    html.H4("Si band structure", className="mb-1"),
                    html.Div(
                        "Silicon · mp-149  /  PBE  /  Electronic band structure",
                        className="small text-muted",
                    ),
                ]
            ),
            html.Span("✓ Completed", className="msp-pill"),
        ],
        className="d-flex justify-content-between align-items-start mb-3",
    )

    structure_panel = html.Div(
        [
            html.Div("Crystal structure", className="msp-eyebrow"),
            fig.graph(fig.structure_figure(height=230)),
            html.Div(
                [
                    html.Span("Si", className="font-monospace me-3"),
                    html.Span(
                        "Fd-3m · diamond cubic · a = 5.43 Å",
                        className="small text-muted",
                    ),
                ]
            ),
        ],
        className="msp-fig-panel h-100",
    )
    bands_panel = html.Div(
        [
            html.Div("Electronic band structure", className="fw-medium"),
            html.Div(
                "Indirect gap · valence (green) and conduction (blue) bands",
                className="small text-muted",
            ),
            fig.graph(fig.band_figure(height=250), interactive=True),
        ],
        className="msp-fig-panel msp-fig-panel-plain h-100",
    )
    figures_row = dbc.Row(
        [
            dbc.Col(structure_panel, md=5, className="mb-3"),
            dbc.Col(bands_panel, md=7, className="mb-3"),
        ]
    )

    finished_jobs = [html.Span(["✓ ", job], className="small") for job in JOBS]
    jobs_bar = html.Div(
        [
            *finished_jobs,
            html.Span("3 / 3 jobs complete", className="msp-eyebrow mb-0 ms-auto"),
        ],
        className="msp-mock-jobs",
    )

    main = html.Div(
        [top_bar, title_row, figures_row, jobs_bar],
        className="msp-mock-main",
    )
    caption = html.Div(
        [
            html.Span(
                "One platform. From input to insight.",
                className="msp-eyebrow mb-0",
            ),
            html.Span(
                "Illustrative workspace · silicon electronic structure",
                className="small text-muted",
            ),
        ],
        className="d-flex justify-content-between flex-wrap gap-2 mt-3",
    )
    return html.Div(
        [
            html.Div(main, className="msp-mock msp-mock-solo"),
            caption,
        ],
        className="mb-5",
    )


def _results_section(explore_href: str) -> html.Section:
    # left column: the pitch
    pitch = dbc.Col(
        [
            html.Div(
                "04 / Results, not just outputs",
                className="msp-eyebrow on-ink",
            ),
            html.H2(
                [
                    "See what your",
                    html.Br(),
                    "material is",
                    html.Br(),
                    "telling you.",
                ]
            ),
            html.P(
                "Bring electronic and phonon band structures into focus with an"
                " interactive view of your calculation results.",
                className="msp-ink-muted my-4",
            ),
            dcc.Link(
                dbc.Button("Explore an example ↗", color="light"),
                href=explore_href,
            ),
            html.Div(
                "Illustrative data / silicon",
                className="msp-eyebrow on-ink mt-5",
            ),
        ],
        lg=5,
        className="mb-4",
    )

    # right column: the example figures
    tabs = dbc.Tabs(
        [
            dbc.Tab(
                fig.graph(fig.band_figure(height=320), interactive=True),
                label="Electronic bands",
                tab_id="bands",
            ),
            dbc.Tab(
                fig.graph(fig.phonon_figure(height=320), interactive=True),
                label="Phonon dispersion",
                tab_id="phonons",
            ),
        ],
        active_tab="phonons",
        className="msp-seg",
    )
    legend = html.Div(
        [
            html.Span("— Acoustic / valence", className="text-success"),
            html.Span("— Optical / conduction", className="text-primary"),
            html.Span("Wave vector →", className="text-muted"),
        ],
        className="d-flex justify-content-between small mt-2",
    )
    results_card = html.Div(
        [
            html.H4("Silicon", className="mb-0"),
            html.Div(
                "Si · mp-149",
                className="font-monospace small text-muted mb-3",
            ),
            tabs,
            legend,
        ],
        className="msp-results-card",
    )
    footer_labels = ("Electronic bands", "Phonon dispersions", "One clear view")
    footer = html.Div(
        [
            html.Span(label, className="msp-eyebrow on-ink mb-0")
            for label in footer_labels
        ],
        className="d-flex justify-content-between msp-results-foot",
    )
    figures = dbc.Col([results_card, footer], lg=7)

    return html.Section(
        dbc.Row([pitch, figures], className="align-items-center"),
        className="msp-band-ink msp-results rounded mt-4",
    )


def _scale_card(
    index: int,
    eyebrow: str,
    title: str,
    lead: str,
    text: str,
    image: str,
    credit: str | None,
) -> dbc.Card:
    ink = index == 2
    picture = html.Div(
        [
            html.Img(src=image, alt=title, className="msp-scale-img"),
            html.Span(credit, className="msp-img-credit") if credit else None,
        ],
        className="msp-scale-figure",
    )
    return dbc.Card(
        [
            picture,
            dbc.CardBody(
                [
                    html.Div(
                        eyebrow,
                        className="msp-eyebrow on-ink" if ink else "msp-eyebrow",
                    ),
                    html.H4(title, className="mt-2"),
                    html.Div(lead, className="mb-2"),
                    html.P(text, className="text-muted small mb-0"),
                ]
            ),
        ],
        className=(
            "h-100 msp-ink msp-scale-card" if ink else "h-100 msp-scale msp-scale-card"
        ),
    )


def _property_tile(key: str, title: str, href: str) -> dcc.Link:
    """A property group of the submit page as a picture tile (images:
    assets/figures/categories)."""
    return dcc.Link(
        [
            html.Img(src=f"/assets/figures/categories/{key}.jpg", alt=""),
            html.Span(title, className="msp-prop-tile-title"),
        ],
        href=href,
        className=f"msp-prop-tile cat-{key}",
    )
