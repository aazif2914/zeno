# Zeno local comparison

The Zeno suite measures 100 offline regression scenarios. The paired comparison measures a separate set of 20 component scenarios. The two scores have different denominators. A win here says nothing about overall assistant quality.

## Reproduce on this Windows laptop

From the source root in PowerShell, use the installed Python environment and local reference snapshots. The second command runs the Zeno suite again before the paired checks. No model key or payment is needed.

```powershell
.venv\Scripts\python.exe -B -m scripts.check_benchmark_100
.venv\Scripts\python.exe -B -m scripts.check_benchmark_100 --downloads "$env:USERPROFILE\Downloads" --torvis "$env:LOCALAPPDATA\Programs\Torvis"
```

The [recorded report](comparison-results.json) contains all scenario IDs, durations and both paired repetitions. The laptop has an Intel Core i3-7100U with four logical processors. The comparisons used Python 3.13, local stock code and disposable data. UI trials used Chrome at 390 × 844 with synthetic messages. No resident models or account connections were needed for these trials.

## What was tested

[Zeno-only runner](../scripts/check_benchmark_100.py) uses 23 original component probes and [77 additional mappings](../scripts/benchmark_cases.py) to named executable regressions. The earlier roadmap assigned ranges, not 77 individual live task specifications. Each mapped case includes the named test's setup, assertions and cleanup. A skip is untested. A failure gives the command for reproducing it. The elapsed times include setup and mocks. They cannot measure model latency, microphone quality, actual GPU throughput or energy use.

[Paired runner](../scripts/compare_local.py) loads local implementations and repeats each group on two fresh profiles. For each reference, only the same five scenarios run against both implementations count. An inconsistent pair is inconclusive. Missing files, changed reference hashes or unusable runtimes are incomplete. The Zeno-only command deliberately reports competitors as unrun. Zeno's earlier development tests influenced the case selection, so this is not a blind evaluation.

| Local reference | Surface and checks | Zeno | Reference |
|---|---|---:|---:|
| OpenJarvis main, package version 0.0.0+unknown | Zeno formula evaluator and actual OpenJarvis CalculatorTool. Cart, discount, negative result, precedence and rejecting division by zero. | 5/5 | 4/5 |
| Brahma AI Evo main, file version 1.0.0.0 | Save to disk, reload, request exact tabs in order. Two tabs, Unicode workspace name, eight tabs, nine tabs and a refused launch. | 5/5 | 3/5 |
| Leon 2.0.0-alpha.0.33 | Zeno reminders and Leon native todo skill with its Python storage SDK. Reload English and Tamil records, confirm pending state, complete one, repeat completion and reload. | 5/5 | 5/5 |
| Torvis 0.7.6.0 | Both phone web interfaces rendering plain text, Tamil, literal markup, a line break and a long reply. | 5/5 | 5/5 |

### Differences and boundaries

- For a zero denominator the criterion was rejection. OpenJarvis reported success with `inf`. This is a difference in numeric policy. No scientific functions or general coding performance were compared.
- The browser launchers were replaced with counters and a deterministic refusal. Brahma requested eight of nine saved Chrome tabs and returned success after the refusal. Zeno requested all nine and returned failure on refusal. Neither case proves a real browser opened or restored a logged-in session.
- Leon's SDK and skill used temporary directories in place of its application profile constants. Zeno reminders and Leon tasks share the tested record semantics. No schedule notifications or voice parsing were compared.
- Torvis used the installed dashboard template with synthetic template fields and a fixture transport. Zeno used the phone web page with fixture HTTP replies. These trials check visible text and the absence of injected markup. They do not test native Android, actual pairing or message delivery over a network.

## What remains

Full-product testing requires comparable clean app profiles, an agreed local model or documented defaults, the same device permissions, a phone for reconnect and revocation, and externally observable completion criteria. No whole-product ranking, account actions, physical microphone or live trading results are implied.
