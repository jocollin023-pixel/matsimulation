# qe band_structure: Si2 (calc-474da2e5febb)

- Status: **completed**; method `pbe`, profile `quick`
- Test run (property not validated yet): True
- Estimated before the run: 0.03 core-hours (2 of 3 stages are estimated from measured jobs; the others use the catalog's default numbers until they have been run once.)

| Stage | State | Elapsed (s) | Cores | CPU time (s) | Core-hours | Peak memory (MB) |
|---|---|---|---|---|---|---|
| relax | COMPLETED | 12.0 | 2 | 16.3 | 0.006667 | 469.6 |
| static | COMPLETED | 12.1 | 2 | 19.5 | 0.006722 | 432.0 |
| nscf_line | COMPLETED | 16.7 | 2 | 28.5 | 0.009278 | 313.1 |

Files: `calculation.json` (the API record, with the plan and estimate), `results/` (the analyzed
results as the Results page receives them), `resource_usage.json` (the measured usage records),
`jobs/<stage>/` (generated inputs and program outputs), `files.txt` (every file of the run
directories, including the binary ones that were not copied).
