# Diagnostic interpretation

## Four-cell contrasts

Absolute differences and relative percentages use the denominator named in each header. Interaction is (D−C)−(B−A), in the metric's native units. Percentage-valued metrics have absolute differences in percentage points and relative percentages use the baseline percentage. Higher elapsed time means slower completion.

| Metric | B−A / A | D−C / C | A−C / C | B−D / D | Interaction |
| --- | --- | --- | --- | --- | --- |
| Decode t/s | -0.35 (-0.41%) | -11.43 (-20.84%) | +30.10 (+54.88%) | +41.18 (+94.84%) | -11.08 |
| Elapsed s | +11.12 (+2.48%) | +169.35 (+29.10%) | -133.19 (-22.88%) | -291.43 (-38.79%) | +158.23 |
| Tasks/min | -0.32 (-2.42%) | -2.32 (-22.54%) | +3.06 (+29.67%) | +5.06 (+63.36%) | -2.00 |
| Expert hit % | -0.30 (-0.38%) | -18.07 (-42.64%) | +35.00 (+82.59%) | +52.77 (+217.14%) | -17.77 |
| Generated tokens | +301.00 (+1.56%) | +1423.00 (+7.78%) | +956.00 (+5.22%) | -166.00 (-0.84%) | +1122.00 |
| DFlash2 acceptance % | +0.12 (+0.16%) | -3.92 (-4.86%) | -4.49 (-5.57%) | -0.45 (-0.59%) | -4.04 |
| Prefill t/s | -25.07 (-2.56%) | -154.52 (-17.51%) | +96.43 (+10.92%) | +225.88 (+31.02%) | -129.45 |

Each cell was measured once in order A, B, C, D. These are descriptive contrasts. There is no estimate of between-run variability. The A/B versus C/D comparison is confounded by time and operating conditions, including automatic expert capacity and the lower D startup PCIe probe.

## Cache effectiveness over time

First and last ten-task groups, weighted by native decode lookups and summed decode time.

| Run | First 10 t/s | Last 10 t/s | First 10 hit % | Last 10 hit % |
| --- | --- | --- | --- | --- |
| A | 90.34 | 81.52 | 78.35 | 75.89 |
| B | 92.70 | 81.71 | 78.32 | 76.41 |
| C | 53.46 | 49.13 | 40.67 | 41.67 |
| D | 46.20 | 42.02 | 27.03 | 24.03 |

A and B have similar measured hit rates at both ends. The difference in the last group is B minus A, in percentage points, and the same comparison is available for every group in groups-of-ten.json. This supports similarity of observed cache effectiveness, with variation across groups. It does not establish convergence of expert membership. The native logs did not record successive expert-ID sets.

The charts decode-by-group.svg and cache-hits-by-group.svg show group-weighted values. Per-task timings and call records are in the parent evidence directory. Task timings include the full task; decode rates exclude prefill and other task overhead. Prompt-cache reuse is a separate counter.

## Profile ranking

Each profile has 10,240 distinct layer/expert pairs across 40 layers and 256 experts per layer. The 20-byte little-endian header is followed by 10,240 uint16 pairs and 10,240 uint32 inverse ranks. The script verified the inverse mapping for every pair. Global Spearman rank correlation is 0.3164 (no ties). Per-layer correlations and counts are in profile-analysis.json.

Global prefix overlap is a ranking comparison, not a reconstruction of actual GPU placement. The installed binary reports byte-budgeted, profile-ranked prefill and elastic capacity changes. Installed documentation describes per-layer allocation in related architectures, but the native implementation for this exact build was not available as source in the installed distribution. Therefore the exact layer quotas, byte packing and selection order cannot be verified retrospectively. No actual GPU membership maps were captured. Do not equate the first N global pairs with the resident set.

| Global prefix N | Intersection | Intersection / N |
| --- | --- | --- |
| 256 | 6 | 2.34% |
| 1024 | 84 | 8.20% |
| 2993 | 1319 | 44.07% |
| 3038 | 1346 | 44.31% |
| 3059 | 1364 | 44.59% |
| 3310 | 1556 | 47.01% |
| 3322 | 1563 | 47.05% |
| 3326 | 1565 | 47.05% |
| 3333 | 1570 | 47.10% |
| 5120 | 3237 | 63.22% |
| 10240 | 10240 | 100.00% |

Profile binaries are excluded. The profile-analysis.json file records per-layer aggregate comparisons.

## Runtime detail

| Run | Model load s | First TTFT s | Page-locked expert RAM GiB | Initial slots | PCIe probe GB/s |
| --- | --- | --- | --- | --- | --- |
| A | 46.9 | 57.5 | 10.89 | 3322 | 12.9 |
| B | 46.7 | 57.6 | 10.85 | 3310 | 12.9 |
| C | 46.8 | 57.7 | 10.45 | 3333 | 12.9 |
| D | 47.4 | 79.6 | 10.29 | 3326 | 10.1 |

Load seconds are the server's model-loaded timer and exclude other startup work. TTFT is the server's rounded first-request value. PCIe probes measure a short host-to-device test. Link generation and lane width were not recorded. Capacity events and sampled adaptive windows are in runtime-events.json. Elastic KV can reclaim expert slots even when adaptive swapping is off. Expert hits and misses cover decode lookups only. Prefill token throughput is available, but prefill expert hit/miss counters and total transfer bytes or copy time were not recorded. Initial profile prefill sizes are logged MB. No conversion to transfer bandwidth is assumed.

## Reference comparison

Jesse reported 68.78 tokens/s and 534.55 s on an RTX 3060 Ti with 16 GB DDR5. These comparisons span different hardware.

| Run | Decode difference vs Jesse | Elapsed difference vs Jesse |
|---|---:|---:|
| A | +16.17 t/s (+23.51%) | -85.706 s (-16.03%) |
| B | +15.82 t/s (+23.00%) | -74.588 s (-13.95%) |
| C | -13.93 t/s (-20.25%) | +47.487 s (+8.88%) |
| D | -25.36 t/s (-36.87%) | +216.840 s (+40.56%) |

## Prefill detail

| Run | First request tokens/s | Subsequent mixed tokens/s |
|---|---:|---:|
| A | 3166.90 | 141.31 |
| B | 3162.90 | 138.45 |
| C | 3156.30 | 126.76 |
| D | 2286.60 | 108.82 |

First request is the uncached prefix. Subsequent requests reuse the growing prefix and include fresh tokens. Rates use engine prompt_n and prompt_ms.

## A/B cache trend

- Tasks 1–10: B minus A decode hit rate -0.02 percentage points.
- Tasks 11–20: B minus A decode hit rate +0.19 percentage points.
- Tasks 21–30: B minus A decode hit rate -0.12 percentage points.
- Tasks 31–40: B minus A decode hit rate -0.49 percentage points.
- Tasks 41–50: B minus A decode hit rate -0.71 percentage points.
- Tasks 51–60: B minus A decode hit rate +0.15 percentage points.
- Tasks 61–70: B minus A decode hit rate -0.59 percentage points.
- Tasks 71–80: B minus A decode hit rate -0.09 percentage points.
- Tasks 81–90: B minus A decode hit rate -1.93 percentage points.
- Tasks 91–100: B minus A decode hit rate +0.52 percentage points.

The gap is not monotonic. Comparable hit rates do not establish equal expert sets.
