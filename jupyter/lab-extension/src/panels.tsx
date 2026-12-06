/**
 * The platform panels: Project launcher, Package Manager, Materials Studio, HPC Monitor, Simulation Center and
 * Results Explorer. Each is a React component shown in a standard JupyterLab main-area widget.
 */
import React, { useCallback, useEffect, useRef, useState } from 'react';

import { api, ApiError, currentProject, IProject, newIdempotencyKey, platform } from './api';

export interface IPanelContext {
  /** Open a file by its path relative to the Jupyter root. */
  openFile: (path: string) => void;
  /** Insert a code cell below the active cell of the current notebook; false when no notebook is open. */
  insertCode: (code: string) => boolean;
  /** Write a text file (path relative to the Jupyter root). */
  saveFile: (path: string, content: string) => Promise<void>;
  /** A path inside a project, relative to the Jupyter root ('' when projects are outside it). */
  projectPath: (project: string, relative: string) => Promise<string>;
}

// --- shared bits -----------------------------------------------------------------------------------------------

function useAsync<T>(load: () => Promise<T>, deps: React.DependencyList): [T | null, string, () => void, boolean] {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setLoading(true);
    load()
      .then(result => live && (setData(result), setError('')))
      .catch((err: ApiError) => live && setError(err.message))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return [data, error, () => setTick(t => t + 1), loading];
}

function useProject(): [string, (slug: string) => void] {
  const [slug, setSlug] = useState(currentProject.get());
  useEffect(() => {
    const listener = (event: Event) => setSlug((event as CustomEvent).detail);
    window.addEventListener('mpp-project-changed', listener);
    return () => window.removeEventListener('mpp-project-changed', listener);
  }, []);
  return [slug, currentProject.set];
}

function Alert({ text, kind = 'error' }: { text: string; kind?: 'error' | 'ok' | 'info' }) {
  return text ? <div className={`mpp-alert mpp-alert-${kind}`}>{text}</div> : null;
}

function Panel({ title, eyebrow, children, actions }: {
  title: string; eyebrow: string; children: React.ReactNode; actions?: React.ReactNode;
}) {
  return (
    <div className="mpp-panel">
      <div className="mpp-panel-head">
        <div>
          <div className="mpp-eyebrow">{eyebrow}</div>
          <h2>{title}</h2>
        </div>
        <div className="mpp-actions">{actions}</div>
      </div>
      {children}
    </div>
  );
}

function ProjectPicker() {
  const [slug, setSlug] = useProject();
  const [data] = useAsync(() => api<{ projects: IProject[] }>('projects'), []);
  const projects = data?.projects ?? [];
  return (
    <label className="mpp-field">
      <span>Project</span>
      <select value={slug} onChange={e => setSlug(e.target.value)}>
        <option value="">Choose a project…</option>
        {projects.map(p => (
          <option key={p.slug} value={p.slug}>{p.name}</option>
        ))}
      </select>
    </label>
  );
}

function NotConnected({ error }: { error: string }) {
  return (
    <Alert
      kind="info"
      text={error || 'JupyterLab is not connected to the platform. Open it from the platform\'s Python Lab page.'}
    />
  );
}

// --- Project launcher -------------------------------------------------------------------------------------------------

export function ProjectLauncher({ ctx }: { ctx: IPanelContext }) {
  const [data, error, reload] = useAsync(() => api<{ projects: IProject[] }>('projects'), []);
  const [name, setName] = useState('');
  const [template, setTemplate] = useState('blank');
  const [message, setMessage] = useState('');
  const create = async () => {
    try {
      const result = await api<{ project: IProject; open: string }>('projects', {
        method: 'POST', body: { name, template }
      });
      currentProject.set(result.project.slug);
      setName('');
      setMessage('');
      reload();
      if (result.open) {
        ctx.openFile(result.open);
      }
    } catch (err) {
      setMessage((err as Error).message);
    }
  };
  return (
    <Panel title="Projects" eyebrow="Organize / Analyze / Reproduce">
      <div className="mpp-card">
        <h3>New project</h3>
        <div className="mpp-row">
          <input placeholder="Project name, e.g. Silicon study" value={name} onChange={e => setName(e.target.value)} />
          <select value={template} onChange={e => setTemplate(e.target.value)}>
            <option value="blank">Blank</option>
            <option value="materials-analysis">Materials analysis</option>
            <option value="results-analysis">Results analysis</option>
          </select>
          <button className="mpp-btn mpp-btn-primary" disabled={!name.trim()} onClick={create}>Create</button>
        </div>
        <Alert text={message} />
        <p className="mpp-muted">
          Each project has <code>notebooks/</code>, <code>data/</code>, <code>results/</code> and its own Python
          environment (Package Manager).
        </p>
      </div>
      <Alert text={error} />
      <div className="mpp-grid">
        {(data?.projects ?? []).map(p => (
          <button key={p.slug} className="mpp-tile" onClick={() => currentProject.set(p.slug)}>
            <strong>{p.name}</strong>
            <span className="mpp-muted">{p.template ?? 'blank'} · {p.has_env ? 'own environment' : 'no environment yet'}</span>
          </button>
        ))}
      </div>
    </Panel>
  );
}

// --- Package Manager -------------------------------------------------------------------------------------------------

interface IEnvStatus {
  exists: boolean;
  kernel: string;
  python?: string;
  busy: { op: string } | null;
  requirements: string[];
  size_mb: number;
  max_env_mb: number;
}

interface IOp {
  id: string;
  op: string;
  state: 'running' | 'done' | 'failed';
  message?: string;
  log: string;
}

export function PackageManager() {
  const [slug] = useProject();
  const [status, statusError, reloadStatus] = useAsync(
    () => (slug ? api<IEnvStatus>(`projects/${slug}/env`) : Promise.resolve(null)), [slug]);
  const [installed, , reloadInstalled] = useAsync(
    () => (slug && status?.exists ? api<{ packages: { name: string; version: string }[] }>(`projects/${slug}/env/installed`)
      : Promise.resolve({ packages: [] })), [slug, status?.exists]);
  const [shared] = useAsync(() => api<{ environments: { name: string; kernel: string; description: string }[] }>(
    'shared-environments'), []);
  const [query, setQuery] = useState('');
  const [hits, setHits] = useState<{ name: string; summary: string; latest: string }[]>([]);
  const [selected, setSelected] = useState('');
  const [versions, setVersions] = useState<{ version: string; installable: boolean; requires_python?: string }[]>([]);
  const [version, setVersion] = useState('');
  const [op, setOp] = useState<IOp | null>(null);
  const [error, setError] = useState('');
  const timer = useRef<number>();

  const poll = useCallback((opId: string) => {
    window.clearInterval(timer.current);
    timer.current = window.setInterval(async () => {
      try {
        const state = await api<IOp>(`projects/${slug}/env/ops/${opId}`);
        setOp(state);
        if (state.state !== 'running') {
          window.clearInterval(timer.current);
          reloadStatus();
          reloadInstalled();
        }
      } catch (err) {
        window.clearInterval(timer.current);
        setError((err as Error).message);
      }
    }, 1500);
  }, [slug]);
  useEffect(() => () => window.clearInterval(timer.current), []);

  const run = async (name: string, packages: { name: string; version?: string }[] = []) => {
    setError('');
    try {
      const { op_id } = await api<{ op_id: string }>(`projects/${slug}/env`, { method: 'POST', body: { op: name, packages } });
      setOp({ id: op_id, op: name, state: 'running', log: '' });
      poll(op_id);
    } catch (err) {
      setError((err as Error).message);
    }
  };
  const search = async () => {
    setError('');
    try {
      setHits((await api<{ results: any[] }>('packages/search', { query: { q: query } })).results);
    } catch (err) {
      setError((err as Error).message);
    }
  };
  const choose = async (name: string) => {
    setSelected(name);
    try {
      const data = await api<{ versions: any[] }>(`packages/${encodeURIComponent(name)}`);
      setVersions(data.versions);
      setVersion(data.versions.find(v => v.installable)?.version ?? '');
    } catch (err) {
      setError((err as Error).message);
    }
  };
  const busy = op?.state === 'running' || !!status?.busy;

  return (
    <Panel title="Package Manager" eyebrow="Project environments · private package index"
      actions={<ProjectPicker />}>
      {!slug && <Alert kind="info" text="Choose or create a project first." />}
      <Alert text={statusError || error} />
      {slug && status && !status.exists && (
        <div className="mpp-card">
          <h3>No environment yet</h3>
          <p className="mpp-muted">Creates an isolated Python environment for this project with a Jupyter kernel
            “Python 3 ({slug})”. Packages come only from the private package index.</p>
          <button className="mpp-btn mpp-btn-primary" disabled={busy} onClick={() => run('create')}>Create environment</button>
        </div>
      )}
      {slug && status?.exists && (
        <>
          <div className="mpp-card">
            <div className="mpp-row mpp-between">
              <div>
                <h3>Environment</h3>
                <span className="mpp-muted">Python {status.python} · kernel <code>{status.kernel}</code> ·
                  {' '}{status.size_mb} MB of {status.max_env_mb} MB</span>
              </div>
              <div className="mpp-row">
                <button className="mpp-btn" disabled={busy} onClick={() => run('sync')} title="Reinstall exactly requirements.lock">Sync from lock</button>
                <button className="mpp-btn" disabled={busy} onClick={() => run('check')}>Check</button>
                <button className="mpp-btn mpp-btn-danger" disabled={busy} onClick={() => {
                  if (window.confirm('Delete this project environment? Notebooks and data stay.')) {
                    run('delete');
                  }
                }}>Delete</button>
              </div>
            </div>
          </div>
          <div className="mpp-columns">
            <div className="mpp-card">
              <h3>Find packages</h3>
              <div className="mpp-row">
                <input placeholder="Search the private index" value={query} onChange={e => setQuery(e.target.value)}
                  onKeyDown={e => e.key === 'Enter' && search()} />
                <button className="mpp-btn" onClick={search}>Search</button>
              </div>
              <ul className="mpp-list">
                {hits.map(h => (
                  <li key={h.name} className={h.name === selected ? 'mpp-selected' : ''} onClick={() => choose(h.name)}>
                    <strong>{h.name}</strong> <span className="mpp-muted">{h.latest}</span>
                    <div className="mpp-muted">{h.summary}</div>
                  </li>
                ))}
              </ul>
              {selected && (
                <div className="mpp-row">
                  <select value={version} onChange={e => setVersion(e.target.value)}>
                    {versions.map(v => (
                      <option key={v.version} value={v.version} disabled={!v.installable}>
                        {v.version}{v.installable ? '' : ` (needs Python ${v.requires_python ?? '?'})`}
                      </option>
                    ))}
                  </select>
                  <button className="mpp-btn mpp-btn-primary" disabled={busy || !version}
                    onClick={() => run('install', [{ name: selected, version }])}>Install {selected} {version}</button>
                </div>
              )}
            </div>
            <div className="mpp-card">
              <h3>Installed ({installed?.packages.length ?? 0})</h3>
              <table className="mpp-table">
                <tbody>
                  {(installed?.packages ?? []).map(p => (
                    <tr key={p.name}>
                      <td>{p.name}</td>
                      <td className="mpp-mono">{p.version}</td>
                      <td>
                        <button className="mpp-link" onClick={() => choose(p.name)}>versions</button>
                        {' '}
                        <button className="mpp-link mpp-danger" disabled={busy}
                          onClick={() => run('remove', [{ name: p.name }])}>remove</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
      {op && (
        <div className="mpp-card">
          <h3>{op.op}: {op.state}</h3>
          <Alert kind={op.state === 'failed' ? 'error' : 'info'} text={op.message ?? ''} />
          <pre className="mpp-log">{op.log}</pre>
        </div>
      )}
      <div className="mpp-card">
        <h3>Shared environments</h3>
        <p className="mpp-muted">Maintained by the administrators; use them as notebook kernels (read-only).</p>
        <ul className="mpp-list">
          {(shared?.environments ?? []).map(e => (
            <li key={e.name}><strong>{e.name}</strong> <code>{e.kernel}</code> <span className="mpp-muted">{e.description}</span></li>
          ))}
          {!shared?.environments.length && <li className="mpp-muted">None configured.</li>}
        </ul>
      </div>
    </Panel>
  );
}

// --- Materials Studio ------------------------------------------------------------------------------------------------

export function MaterialsStudio({ ctx }: { ctx: IPanelContext }) {
  const [slug] = useProject();
  const [search, setSearch] = useState('');
  const [data, error] = useAsync(() => platform<{ results: any[] }>('materials/', { query: { search } }), [search]);
  const [detail, setDetail] = useState<any>(null);
  const [message, setMessage] = useState('');
  const open = async (id: string) => {
    try {
      setDetail(await platform(`materials/${id}/structure/`));
    } catch (err) {
      setMessage((err as Error).message);
    }
  };
  const save = async () => {
    if (!slug || !detail) {
      return;
    }
    const file = `${detail.material_id}.json`;
    try {
      const target = await ctx.projectPath(slug, `data/${file}`);
      if (!target) {
        throw new Error('The projects folder is outside the JupyterLab file browser.');
      }
      await ctx.saveFile(target, JSON.stringify(detail.structure, null, 1));
      const inserted = ctx.insertCode(
        `import json\nfrom pymatgen.core import Structure\n\nstructure = Structure.from_dict(json.load(open("../data/${file}")))\nstructure`);
      setMessage(`Saved data/${file}` + (inserted ? ' and inserted loading code into the notebook.' : '.'));
    } catch (err) {
      setMessage((err as Error).message);
    }
  };
  return (
    <Panel title="Materials Studio" eyebrow="Structures from the platform" actions={<ProjectPicker />}>
      {error ? <NotConnected error={error} /> : null}
      <div className="mpp-columns">
        <div className="mpp-card">
          <input placeholder="Search materials" value={search} onChange={e => setSearch(e.target.value)} />
          <ul className="mpp-list">
            {(data?.results ?? []).map(m => (
              <li key={m.material_id} onClick={() => open(m.material_id)}
                className={detail?.material_id === m.material_id ? 'mpp-selected' : ''}>
                <strong>{m.name}</strong> <span className="mpp-muted">{m.formula} · {m.spacegroup?.symbol}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="mpp-card">
          {detail ? (
            <>
              <h3>{detail.summary?.formula ?? detail.material_id}</h3>
              <table className="mpp-table"><tbody>
                {Object.entries(detail.summary ?? {}).filter(([, v]) => typeof v !== 'object').map(([k, v]) => (
                  <tr key={k}><td>{k}</td><td className="mpp-mono">{String(v)}</td></tr>
                ))}
              </tbody></table>
              <button className="mpp-btn mpp-btn-primary" disabled={!slug} onClick={save}>
                Use in project {slug || '(choose one)'}
              </button>
            </>
          ) : <p className="mpp-muted">Choose a material.</p>}
          <Alert kind="info" text={message} />
        </div>
      </div>
    </Panel>
  );
}

// --- HPC Monitor -------------------------------------------------------------------------------------------------------

export function HpcMonitor() {
  const [cluster, clusterError, reloadCluster] = useAsync(() => platform<any>('cluster/summary/'), []);
  const [jobs, jobsError, reloadJobs] = useAsync(() => api<any>('hpc/jobs'), []);
  useEffect(() => {
    const id = window.setInterval(() => (reloadCluster(), reloadJobs()), 30000);
    return () => window.clearInterval(id);
  }, []);
  const cpus = cluster?.cpus;
  return (
    <Panel title="HPC Monitor" eyebrow="Cluster and your jobs"
      actions={<button className="mpp-btn" onClick={() => (reloadCluster(), reloadJobs())}>Refresh</button>}>
      {clusterError ? <NotConnected error={clusterError} /> : null}
      {cluster?.available && (
        <div className="mpp-stats">
          <div className="mpp-stat"><span>Nodes</span><strong>{cluster.nodes_total}</strong></div>
          <div className="mpp-stat"><span>CPUs in use</span><strong>{cpus?.allocated} / {cpus?.total}</strong></div>
          <div className="mpp-stat"><span>Running jobs</span><strong>{cluster.queue?.running ?? '—'}</strong></div>
          <div className="mpp-stat"><span>Pending jobs</span><strong>{cluster.queue?.pending ?? '—'}</strong></div>
        </div>
      )}
      {cluster?.partitions && (
        <div className="mpp-card">
          <h3>Partitions</h3>
          <table className="mpp-table"><thead><tr><th>Partition</th><th>Nodes</th><th>CPUs free</th><th>States</th></tr></thead>
            <tbody>{cluster.partitions.map((p: any) => (
              <tr key={p.partition}><td>{p.partition}{p.default ? ' *' : ''}</td><td>{p.nodes}</td>
                <td>{p.cpus_idle} / {p.cpus_total}</td>
                <td className="mpp-muted">{Object.entries(p.state_counts ?? {}).map(([k, v]) => `${k} ${v}`).join(', ')}</td></tr>
            ))}</tbody></table>
        </div>
      )}
      <div className="mpp-card">
        <h3>Your jobs</h3>
        <Alert text={jobsError || (jobs && !jobs.available ? jobs.reason : '')} />
        <table className="mpp-table">
          <thead><tr><th>Job</th><th>Name</th><th>State</th><th>Partition</th><th>Nodes</th><th>CPUs</th><th>Elapsed</th><th>Limit</th><th>Reason</th></tr></thead>
          <tbody>{(jobs?.jobs ?? []).map((j: any) => (
            <tr key={j.job_id} className={j.job_id === jobs.this_session ? 'mpp-selected' : ''}>
              <td className="mpp-mono">{j.job_id}</td><td>{j.interactive ? `${j.name} (this lab)` : j.name}</td>
              <td>{j.state}</td><td>{j.partition}</td><td>{j.nodes}</td><td>{j.cpus}</td><td>{j.elapsed}</td>
              <td>{j.time_limit}</td><td className="mpp-muted">{j.reason}</td></tr>
          ))}</tbody>
        </table>
      </div>
    </Panel>
  );
}

// --- Simulation Center -----------------------------------------------------------------------------------------------

export function SimulationCenter() {
  const [slug] = useProject();
  const [materials, connError] = useAsync(() => platform<{ results: any[] }>('materials/'), []);
  const [programs] = useAsync(() => platform<any>('modeling-programs/'), []);
  const [material, setMaterial] = useState('');
  const [program, setProgram] = useState('');
  const [properties, setProperties] = useState<string[]>([]);
  const [available] = useAsync(
    () => (program ? platform<any>(`modeling-programs/${program}/properties/`) : Promise.resolve(null)), [program]);
  const [plan, setPlan] = useState<any>(null);
  const [message, setMessage] = useState('');
  const [result, setResult] = useState<any>(null);
  const programList: any[] = Array.isArray(programs) ? programs : programs?.results ?? [];
  const propertyList: any[] = Array.isArray(available) ? available : available?.results ?? available?.properties ?? [];
  const request = () => ({ material_id: material, program_id: program, properties, parameters: {} });
  const doPlan = async () => {
    setMessage('');
    setResult(null);
    try {
      setPlan(await platform('calculations/plan/', { method: 'POST', body: request() }));
    } catch (err) {
      setMessage((err as Error).message);
    }
  };
  const submit = async () => {
    try {
      const body = await api<any>(`projects/${slug}/submit`, {
        method: 'POST', body: { request: request() }, headers: { 'Idempotency-Key': newIdempotencyKey() }
      });
      setResult(body.calculation);
    } catch (err) {
      setMessage((err as Error).message);
    }
  };
  return (
    <Panel title="Simulation Center" eyebrow="Calculations on the cluster, through the platform"
      actions={<ProjectPicker />}>
      {connError ? <NotConnected error={connError} /> : null}
      <p className="mpp-muted">Multi-node calculations run as platform jobs: the platform's limits, approval and
        accounting apply, and results appear in the Results Explorer.</p>
      <div className="mpp-card">
        <div className="mpp-row">
          <label className="mpp-field"><span>Material</span>
            <select value={material} onChange={e => setMaterial(e.target.value)}>
              <option value="">Choose…</option>
              {(materials?.results ?? []).map(m => <option key={m.material_id} value={m.material_id}>{m.name} ({m.formula})</option>)}
            </select></label>
          <label className="mpp-field"><span>Program</span>
            <select value={program} onChange={e => (setProgram(e.target.value), setProperties([]))}>
              <option value="">Choose…</option>
              {programList.map(p => <option key={p.program_id} value={p.program_id}>{p.name}</option>)}
            </select></label>
        </div>
        <div className="mpp-chips">
          {propertyList.map((p: any) => {
            const id = p.property_id ?? p.id;
            const on = properties.includes(id);
            return (
              <button key={id} className={`mpp-chip ${on ? 'on' : ''}`}
                onClick={() => setProperties(on ? properties.filter(x => x !== id) : [...properties, id])}>
                {p.name ?? id}
              </button>
            );
          })}
        </div>
        <div className="mpp-row">
          <button className="mpp-btn" disabled={!material || !program || !properties.length} onClick={doPlan}>Estimate</button>
          <button className="mpp-btn mpp-btn-primary" disabled={!plan || !slug || !plan.valid} onClick={submit}>Submit</button>
        </div>
        <Alert text={message} />
      </div>
      {plan && (
        <div className="mpp-card">
          <h3>{plan.valid ? 'Plan' : 'Problems'}</h3>
          {(plan.errors ?? []).map((e: any, i: number) => <Alert key={i} text={typeof e === 'string' ? e : e.message} />)}
          {plan.estimate && (
            <div className="mpp-stats">
              <div className="mpp-stat"><span>Core-hours</span><strong>{plan.estimate.total_core_hours}</strong></div>
              <div className="mpp-stat"><span>Runtime (h)</span><strong>{plan.estimate.estimated_runtime_hours}</strong></div>
              <div className="mpp-stat"><span>Stages</span><strong>{plan.estimate.stages?.length}</strong></div>
            </div>
          )}
        </div>
      )}
      {result && <Alert kind="ok" text={`Submitted ${result.calculation_id} (${result.status}).`} />}
    </Panel>
  );
}

// --- Results Explorer ------------------------------------------------------------------------------------------------

export function ResultsExplorer({ ctx }: { ctx: IPanelContext }) {
  const [slug] = useProject();
  const [list, error, reload] = useAsync(() => platform<{ results: any[] }>('calculations/', { query: { page_size: '50' } }), []);
  const [selected, setSelected] = useState<any>(null);
  const [overview, setOverview] = useState<any>(null);
  const [message, setMessage] = useState('');
  const open = async (calc: any) => {
    setSelected(calc);
    setOverview(null);
    setMessage('');
    if (calc.status === 'completed' || calc.status === 'partially_completed') {
      try {
        setOverview(await platform(`calculations/${calc.calculation_id}/results/`));
      } catch (err) {
        setMessage((err as Error).message);
      }
    }
  };
  const importResults = async () => {
    try {
      const body = await api<{ files: string[] }>(`projects/${slug}/results/${selected.calculation_id}`, { method: 'POST' });
      setMessage(`Copied into the project: ${body.files.join(', ')}`);
      ctx.insertCode(`import pandas as pd\n\ndos = pd.read_csv("../results/${selected.calculation_id}/dos.csv")\ndos.head()`);
    } catch (err) {
      setMessage((err as Error).message);
    }
  };
  return (
    <Panel title="Results Explorer" eyebrow="Your calculations" actions={
      <>
        <ProjectPicker />
        <button className="mpp-btn" onClick={reload}>Refresh</button>
      </>
    }>
      {error ? <NotConnected error={error} /> : null}
      <div className="mpp-columns">
        <div className="mpp-card">
          <table className="mpp-table">
            <thead><tr><th>Calculation</th><th>Material</th><th>Program</th><th>Status</th></tr></thead>
            <tbody>{(list?.results ?? []).map(c => (
              <tr key={c.calculation_id} onClick={() => open(c)}
                className={selected?.calculation_id === c.calculation_id ? 'mpp-selected' : ''}>
                <td className="mpp-mono">{c.calculation_id}</td><td>{c.material}</td><td>{c.program}</td><td>{c.status}</td></tr>
            ))}</tbody>
          </table>
        </div>
        <div className="mpp-card">
          {selected ? (
            <>
              <h3>{selected.calculation_id}</h3>
              <p className="mpp-muted">{selected.material} · {selected.method} · {selected.status}</p>
              {overview && (
                <div className="mpp-stats">
                  <div className="mpp-stat"><span>Energy (eV)</span><strong>{overview.energy_ev?.toFixed?.(4) ?? '—'}</strong></div>
                  <div className="mpp-stat"><span>Band gap (eV)</span><strong>{overview.band_gap?.energy_ev?.toFixed?.(3) ?? '—'}</strong></div>
                  <div className="mpp-stat"><span>Available</span><strong>{(overview.available ?? []).join(', ') || '—'}</strong></div>
                </div>
              )}
              <button className="mpp-btn mpp-btn-primary" disabled={!overview || !slug} onClick={importResults}>
                Import into {slug || 'a project'}
              </button>
              {slug && overview && (
                <button className="mpp-btn" onClick={async () => {
                  const path = await ctx.projectPath(slug, `results/${selected.calculation_id}/dos.csv`);
                  if (path) {
                    ctx.openFile(path);
                  }
                }}>Open imported DOS</button>
              )}
            </>
          ) : <p className="mpp-muted">Choose a calculation.</p>}
          <Alert kind="info" text={message} />
        </div>
      </div>
    </Panel>
  );
}
