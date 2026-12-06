/**
 * mpp-jupyterlab: the materials platform's JupyterLab 4 extension.
 *
 * JupyterLab itself is unchanged (notebook editor, terminal, file browser, kernels); this adds:
 *  - themes "MPP Light" / "MPP Dark" (the stock themes plus the platform's colours and type) and a top-bar logo;
 *  - a scientific sidebar and a "Materials Platform" launcher category;
 *  - panels: Projects, Package Manager, Materials Studio, HPC Monitor, Simulation Center, Results Explorer.
 * Every plugin can be disabled on its own (`jupyter labextension disable mpp-jupyterlab:<plugin>`).
 */
import {
  ILabShell,
  JupyterFrontEnd,
  JupyterFrontEndPlugin
} from '@jupyterlab/application';
import { ICommandPalette, IThemeManager, MainAreaWidget, ReactWidget } from '@jupyterlab/apputils';
import { ILauncher } from '@jupyterlab/launcher';
import { INotebookTracker, NotebookActions } from '@jupyterlab/notebook';
import { LabIcon } from '@jupyterlab/ui-components';
import { Widget } from '@lumino/widgets';
import React from 'react';

import { api, currentProject } from './api';
import {
  HpcMonitor,
  IPanelContext,
  MaterialsStudio,
  PackageManager,
  ProjectLauncher,
  ResultsExplorer,
  SimulationCenter
} from './panels';

const LOGO_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect width="24" height="24" rx="6" fill="#f0531c"/>' +
  '<path d="M12 5.5 18 9v6l-6 3.5L6 15V9z" fill="none" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/>' +
  '<path d="M6 9l6 3.5L18 9M12 12.5V18.5" fill="none" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
const SIDEBAR_SVG =
  // outline icon: the jp-icon3 class recolours the stroke for the theme (shapes keep fill="none")
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><g class="jp-icon3" stroke="#616161" stroke-width="1.6">' +
  '<circle cx="12" cy="12" r="2" fill="none"/><ellipse cx="12" cy="12" rx="9" ry="3.6" fill="none"/>' +
  '<ellipse cx="12" cy="12" rx="9" ry="3.6" transform="rotate(60 12 12)" fill="none"/>' +
  '<ellipse cx="12" cy="12" rx="9" ry="3.6" transform="rotate(120 12 12)" fill="none"/></g></svg>';

const logoIcon = new LabIcon({ name: 'mpp-jupyterlab:logo', svgstr: LOGO_SVG });
const sidebarIcon = new LabIcon({ name: 'mpp-jupyterlab:sidebar', svgstr: SIDEBAR_SVG });

interface IPanelSpec {
  id: string;
  label: string;
  caption: string;
  render: (ctx: IPanelContext) => JSX.Element;
}

const PANELS: IPanelSpec[] = [
  { id: 'projects', label: 'Projects', caption: 'Create and open projects', render: ctx => <ProjectLauncher ctx={ctx} /> },
  { id: 'packages', label: 'Package Manager', caption: 'Project environments from the private package index',
    render: () => <PackageManager /> },
  { id: 'materials', label: 'Materials Studio', caption: 'Structures from the platform',
    render: ctx => <MaterialsStudio ctx={ctx} /> },
  { id: 'hpc', label: 'HPC Monitor', caption: 'Cluster status and your Slurm jobs', render: () => <HpcMonitor /> },
  { id: 'simulations', label: 'Simulation Center', caption: 'Submit calculations through the platform',
    render: () => <SimulationCenter /> },
  { id: 'results', label: 'Results Explorer', caption: 'Calculation results into your projects',
    render: ctx => <ResultsExplorer ctx={ctx} /> }
];

/** Themes: stock JupyterLab light/dark styles + the platform palette (style/index.css, scoped by theme name). */
const themes: JupyterFrontEndPlugin<void> = {
  id: 'mpp-jupyterlab:themes',
  description: 'MPP Light and MPP Dark themes',
  autoStart: true,
  requires: [IThemeManager],
  activate: (app: JupyterFrontEnd, manager: IThemeManager) => {
    manager.register({
      name: 'MPP Light',
      displayName: 'MPP Light',
      isLight: true,
      themeScrollbars: false,
      load: () => manager.loadCSS('@jupyterlab/theme-light-extension/index.css'),
      unload: () => Promise.resolve(undefined)
    });
    manager.register({
      name: 'MPP Dark',
      displayName: 'MPP Dark',
      isLight: false,
      themeScrollbars: true,
      load: () => manager.loadCSS('@jupyterlab/theme-dark-extension/index.css'),
      unload: () => Promise.resolve(undefined)
    });
  }
};

/** The platform logo and name in the top bar. */
const branding: JupyterFrontEndPlugin<void> = {
  id: 'mpp-jupyterlab:branding',
  description: 'Materials platform logo in the top bar',
  autoStart: true,
  requires: [ILabShell],
  activate: (app: JupyterFrontEnd, shell: ILabShell) => {
    const logo = new Widget();
    logo.id = 'mpp-logo';
    logo.addClass('mpp-logo');
    logoIcon.element({ container: logo.node, elementPosition: 'center', height: '24px', width: '24px' });
    const name = document.createElement('span');
    name.textContent = 'Materials Simulation Platform';
    logo.node.appendChild(name);
    shell.add(logo, 'top', { rank: 0 });
    api<{ platform_url: string }>('config')
      .then(config => {
        if (config.platform_url) {
          logo.node.title = 'Back to the platform';
          logo.node.addEventListener('click', () => window.open(config.platform_url, '_blank', 'noopener'));
          logo.addClass('mpp-logo-link');
        }
      })
      .catch(() => undefined);
  }
};

function makeContext(app: JupyterFrontEnd, tracker: INotebookTracker | null): IPanelContext {
  let projectsRel: Promise<string | null> | null = null;
  return {
    openFile: path => void app.commands.execute('docmanager:open', { path }),
    insertCode: code => {
      const panel = tracker?.currentWidget;
      if (!panel) {
        return false;
      }
      NotebookActions.insertBelow(panel.content);
      const cell = panel.content.activeCell;
      if (!cell) {
        return false;
      }
      cell.model.sharedModel.setSource(code);
      app.shell.activateById(panel.id);
      return true;
    },
    saveFile: async (path, content) => {
      await app.serviceManager.contents.save(path, { type: 'file', format: 'text', content });
    },
    projectPath: async (project, relative) => {
      projectsRel ??= api<{ projects_dir_rel: string | null }>('config').then(c => c.projects_dir_rel);
      const rel = await projectsRel;
      if (rel === null) {
        return '';
      }
      return [rel, project, relative].filter(Boolean).join('/');
    }
  };
}

/** The panels, their commands, the launcher category and the sidebar. */
const panels: JupyterFrontEndPlugin<void> = {
  id: 'mpp-jupyterlab:panels',
  description: 'Projects, Package Manager, Materials Studio, HPC Monitor, Simulation Center, Results Explorer',
  autoStart: true,
  requires: [ILabShell],
  optional: [ILauncher, ICommandPalette, INotebookTracker],
  activate: (app: JupyterFrontEnd, shell: ILabShell, launcher: ILauncher | null,
    palette: ICommandPalette | null, tracker: INotebookTracker | null) => {
    const ctx = makeContext(app, tracker);
    const open: Record<string, MainAreaWidget | null> = {};
    PANELS.forEach((spec, rank) => {
      const command = `mpp-jupyterlab:open-${spec.id}`;
      app.commands.addCommand(command, {
        label: spec.label,
        caption: spec.caption,
        icon: rank === 0 ? logoIcon : sidebarIcon,
        execute: () => {
          let widget = open[spec.id];
          if (!widget || widget.isDisposed) {
            const content = ReactWidget.create(spec.render(ctx));
            content.addClass('mpp-content');
            widget = new MainAreaWidget({ content });
            widget.id = `mpp-${spec.id}`;
            widget.title.label = spec.label;
            widget.title.icon = sidebarIcon;
            widget.title.closable = true;
            open[spec.id] = widget;
          }
          if (!widget.isAttached) {
            shell.add(widget, 'main');
          }
          shell.activateById(widget.id);
        }
      });
      launcher?.add({ command, category: 'Materials Platform', rank });
      palette?.addItem({ command, category: 'Materials Platform' });
    });

    const sidebar = ReactWidget.create(
      <Sidebar onOpen={id => void app.commands.execute(`mpp-jupyterlab:open-${id}`)} />
    );
    sidebar.id = 'mpp-sidebar';
    sidebar.title.icon = sidebarIcon;
    sidebar.title.caption = 'Materials Platform';
    sidebar.addClass('mpp-sidebar');
    shell.add(sidebar, 'left', { rank: 150 });
  }
};

function Sidebar({ onOpen }: { onOpen: (id: string) => void }) {
  const [config, setConfig] = React.useState<{ platform_connected: boolean } | null>(null);
  const [project, setProject] = React.useState(currentProject.get());
  React.useEffect(() => {
    api('config').then(setConfig).catch(() => setConfig({ platform_connected: false }));
    const listener = (event: Event) => setProject((event as CustomEvent).detail);
    window.addEventListener('mpp-project-changed', listener);
    return () => window.removeEventListener('mpp-project-changed', listener);
  }, []);
  return (
    <div className="mpp-sidebar-body">
      <div className="mpp-eyebrow">Materials Platform</div>
      <div className="mpp-sidebar-project">
        Project: <strong>{project || 'none'}</strong>
      </div>
      <div className={`mpp-dot ${config?.platform_connected ? 'ok' : 'off'}`}>
        {config?.platform_connected ? 'Connected to the platform' : 'Not connected to the platform'}
      </div>
      <nav>
        {PANELS.map(p => (
          <button key={p.id} className="mpp-sidebar-item" onClick={() => onOpen(p.id)} title={p.caption}>
            <span>{p.label}</span>
            <small>{p.caption}</small>
          </button>
        ))}
      </nav>
    </div>
  );
}

export default [themes, branding, panels];
