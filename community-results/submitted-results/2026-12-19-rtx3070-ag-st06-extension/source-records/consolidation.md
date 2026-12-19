# AG-ST06 A–H consolidation

A/B/E/F/G/H used adaptive swapping on. C/D used it off. A–D used 512 MiB reserve, E–H used 256 MiB. A/C/E/G used the bundled profile; B/D/F/H used the trained profile.

| Run | Passed | Decode t/s | Prefill t/s | Expert hit % | DFlash2 % | Initial slots | Elapsed s | Min RAM MiB | Ready GPU used/free MiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 100/100 | 84.95 | 979.16 | 77.37 | 76.12 | 3322 | 448.84 | 6973 | 7448/571 |
| B | 100/100 | 84.60 | 954.09 | 77.08 | 76.24 | 3310 | 459.96 | 7147 | 7448/571 |
| C | 100/100 | 54.85 | 882.73 | 42.37 | 80.61 | 3333 | 582.04 | 6048 | 7448/571 |
| D | 100/100 | 43.42 | 728.21 | 24.30 | 76.69 | 3326 | 751.39 | 6730 | 7449/570 |
| E | 100/100 | 87.38 | 1,042.92 | 79.46 | 76.38 | 3566 | 433.69 | 5590 | 7674/345 |
| F | 100/100 | 88.31 | 1,031.04 | 79.77 | 76.99 | 3529 | 430.24 | 5838 | 7686/333 |
| G | 100/100 | 95.60 | 1,089.04 | 80.75 | 75.89 | 3810 | 408.39 | 7991 | 7774/245 |
| H | 99/100 | 99.34 | 1,079.53 | 80.88 | 76.33 | 3729 | 397.90 | 6430 | 7717/302 |

## Comparisons

| Metric | E → G | F → H | G → H |
|---|---:|---:|---:|
| Decode t/s | +8.22 (+9.41%) | +11.03 (+12.49%) | +3.74 (+3.91%) |
| Elapsed s | -25.30 (-5.83%) | -32.34 (-7.52%) | -10.49 (-2.57%) |
| Prefill t/s | +46.12 (+4.42%) | +48.49 (+4.70%) | -9.51 (-0.87%) |
| Expert hit pp | +1.29 (+1.62%) | +1.11 (+1.39%) | +0.13 (+0.16%) |
| DFlash2 pp | -0.49 (-0.64%) | -0.66 (-0.86%) | +0.44 (+0.58%) |
| Initial slots | +244.00 (+6.84%) | +200.00 (+5.67%) | -81.00 (-2.13%) |

Percentages use the first run as denominator. Hit and acceptance absolute differences are percentage points. G/H have single observations and uncontrolled desktop conditions. The H failure and different generated-token counts affect end-to-end comparisons.

## H task 96

Fixture record 2694 expects lookup_inventory with PROJECT-147138. The first tool call supplied PROJECT-540679. The benchmark rejected it as “Incorrect tool or arguments”. The source fixture confirms the expected identifier. Tasks 95 and 97 passed, and server stderr was empty.

Incorrect model tool argument, caught by the benchmark validator. The expected identifier matches the source fixture. No evidence of an infrastructure failure; the underlying reason for the model choosing the wrong identifier is unknown.

## Memory and conditions

| Run | GPU before used/free MiB | GPU ready used/free MiB | GPU end used/free MiB | Available RAM before/ready/end MiB |
|---|---:|---:|---:|---:|
| E | 785/7234 | 7674/345 | 7662/357 | Not recorded / Not recorded / Not recorded |
| F | 886/7133 | 7686/333 | 7649/370 | Not recorded / Not recorded / Not recorded |
| G | 529/7490 | 7774/245 | 7650/369 | 25711 / 9562 / 8247 |
| H | 582/7437 | 7717/302 | 7649/370 | 25815 / 9657 / 6451 |

GPU snapshots are not peak measurements. G/H both logged 12.9 GB/s PCIe probes; compare original probes in consolidated-A-H.json. Automatic cache sizing, available VRAM and operating conditions vary. No causal or statistical significance claim is supported.

## H evidence

{
  "task": 96,
  "record": 2694,
  "expected": [
    "lookup_inventory",
    {
      "identifier": "PROJECT-147138"
    }
  ],
  "actual": [
    "lookup_inventory",
    {
      "identifier": "PROJECT-540679"
    }
  ],
  "classification": "Incorrect model tool argument, caught by the benchmark validator. The expected identifier matches the source fixture. No evidence of an infrastructure failure; the underlying reason for the model choosing the wrong identifier is unknown.",
  "adjacent_tasks": "95 and 97 passed",
  "server_stderr_bytes": 0,
  "note": "The harness rejected the first tool call. H completed 100 tasks with 99 passes, so its throughput includes the failed task."
}

Full raw results remain in their original run directories. The machine-readable consolidation retains task totals, token counts, hit/miss counts, allocation events, GPU snapshots and available RAM measurements.
