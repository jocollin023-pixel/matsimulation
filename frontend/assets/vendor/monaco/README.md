# Monaco Editor 0.58.0 (vendored)

The code editor of the Python Lab (frontend/assets/lab-notebook.js), served from this app so the
platform works without internet access. Dash does not load these files by itself (`assets_ignore`
in frontend/app.py); the notebook page loads `vs/loader.js` on demand.

- Source: npm `monaco-editor@0.58.0`, `min/vs`
  (tarball sha512 `Lj5hlfT4zdM5GSG9VxTHslWnwibGBvO6d9Mq/+9zmb1CkTZnib4+uAZUKl1zg+tMHRgY2OGax6hHKZNBtldR1g==`)
- License: MIT, see `LICENSE.txt`; bundled third-party code: `ThirdPartyNotices.txt`
- Removed to save space (never loaded by a Python/Markdown editor): the TypeScript, CSS, HTML and JSON
  language workers (`vs/assets/{ts,css,html,json}.worker-*.js`) and the non-English UI translations
  (`vs/nls/lang`).

To update: download the new `monaco-editor` tarball from npm, replace `vs/` with its `min/vs`, remove
the same files, and update this note.
