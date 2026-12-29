Japanese version: [README.ja.md](README.ja.md)

# Probabilistic Waveform Design（確率波形設計法）

**Status:** Research note / work in progress — by そらひびき (sorahibiki)

**Name note:** Formerly published as the Vector Amplification Method （ベクトル増幅法）; renamed on 2026-12-29 because the measured mechanism is probability-distribution readout, not embedding vectors.

**Abstract (EN):** This repository documents an engineering integration for AI-assisted narrative design (storyboards / "name"). Known components — calibrated log-probability measurement of text, emotional-arc targets, and iterative refinement with external verification — are combined into a single protocol that runs against a local LLM treated as a black box. Design decisions (which elements to place in a scene, which scenes to revise) are grounded in a measurable criterion: the target emotion waveform of each scene, measured by behavioral PMI (log-probability differences). The writer model is never modified — no fine-tuning, no LoRA, no activation steering. Measured evidence, including negative results and known limitations, is documented below.

---

## Motivation

The problem addressed here is the following. When an LLM is made to produce a narrative, it remains undetermined during generation which function each scene serves within the work as a whole, which elements amplify the intended emotion, and which elements attenuate it. The selection of elements is left to the model's implicit habits, and the designer has no quantitative grounds for "why this element is placed here".

In the author's original words: "When I have an LLM make something, it cannot envision the function of each scene. I want a method that treats the LLM as a kind of average human state and lets me design what emotions the other party should feel."

The purpose of this repository is to present, for this problem, a measurable design criterion and a protocol for operating it. The criterion for judgment throughout is "can it actually be transferred into design work"; measurement results that failed to transfer are recorded with the same weight as those that succeeded.

## Method overview and Protocol v2

The core instrument is behavioral PMI (Mode 2A). Whether an element x amplifies an emotion axis M is measured by a difference of the model's conditional log probabilities:

```
ΔM(x | context) = log P(strong-emotion-side response | context + x) − log P(weak-emotion-side response | context + x)
              (with an empty-context baseline subtracted, and calibration across a different framing)
```

Protocol v2 consists of the following 6 steps.

1. **Target-waveform ledger** — For each scene, the waveform of the target emotion axes (basic 6 axes + genre-extension axes) is fixed in advance
2. **Pre-writing counterfactual Δ screening** — The effect of including / excluding a design element on the target axes is measured in advance, and elements are selected on that basis (causal minimal-pair method)
3. **First draft under soft guidelines** — The ledger is handed to the writer not as a hard constraint but as natural-language emphasis guidelines
4. **Inspection with the instruments** — The deviation between the first draft's measured trajectory and the target waveform is diagnosed axis by axis
5. **Clean-sheet pinpoint revision + monotonic-improvement gate** — Only the deviating parts are rewritten from a blank page, without pasting in the original draft, and monotonic improvement is confirmed with a multi-criterion gate
6. **Logic-continuity checks** — Failures that emotion measurement cannot pick up are detected by automatic auditing of state invariants (e.g. in-story numerical values running backwards) and of character speech patterns

For details of the procedure, see [docs/FORWARD_DESIGN_MANUAL_V2.md](docs/FORWARD_DESIGN_MANUAL_V2.md); for the definition of the method and the history of its validation, see [docs/METHOD_OVERVIEW.md](docs/METHOD_OVERVIEW.md).

## Why behavioral PMI

The position taken by this method is that the judgment criterion should not be newly created outside the model, but read out from the probability distribution the model itself has learned. Behavioral PMI is a query against that distribution; it is not a method that bolts on an external classifier or a human-written scoring sheet.

This position is the author's interpretation. What can be said in relation to the validation record is only that it is consistent with it: the approach of using static external embeddings as the criterion was rejected by measurement (Steps 0–4), and the approach of querying the model's own behavioral probabilities functioned as a selection criterion. This does not prove the causal claim that the method works because it follows the model's own weights.

## Experiment environment

- **Measurement model**: Muse-Glimmer-1.5-30B-heretic-v2 (Q4_K_M GGUF), served by llama-server (llama.cpp) and used read-only over its HTTP API (`/completion`, etc.). The llama.cpp / llama-server version is not recorded in the experiment logs.
- **Model source**: The weights are `meepen/Muse-Glimmer-1.5-30B-heretic-v2` on Hugging Face (a community modification of the official model `meta-models/Muse-Glimmer-1.5-30B`). The Q4_K_M GGUF used was converted and generated locally from those BF16 weights (it is not a downloaded distributed GGUF).
- **Separation of measurement and generation in EXP-D (the main experiment)**: The name drafts were written by an external agent (Gemini family), and the local model was dedicated to measurement. However, the included code (`code/`) has a single-client structure and does not reproduce this separation (see Limitations (b)).
- Measurement calls are short (approx. 0.23 seconds per call at validation time).

## Measured results

All figures are quoted from the experiment records. Negative results are included.

### Steps 0–4 (instrument selection, 2026-12-26)

| Step | Result |
|---|---|
| Static embeddings | **Rejected.** Character-type artifacts were dominant; cross-script AUC 0.000 / 0.286 / 0.000 |
| PromptEOL contextual vector bank | Stage-1 recall at best 27.8% (acceptance line 80%); **not adopted** |
| Behavioral PMI (Mode 2A) | **Adopted.** Step 2: cross-script AUC 0.986 / 1.000 / 1.000; attenuator detection 84/84 (ΔM<0) |
| Step 4: 3-arm blind test (ledger / free improvisation / placebo ledger) | The PMI ledger beat the placebo **6/6** (selection functioned). However, when the ledger was handed over as a hard generation constraint, it lost to free improvisation **4/6** (mean rank: ledger 1.67 vs improvisation 1.33). This loss led to the design of Protocol v2 (the ledger is handed over as a target waveform, and the text is written under soft guidelines) |

### EXP-B (reverse extraction from a masterpiece, 2026-12-28)

From a controlled pair — Edogawa Ranpo's "Nisen Dōka" (『二銭銅貨』, the masterpiece side) and "Osoroshiki Sakugo" (『恐ろしき錯誤』, the contrast) — structure was extracted and reverse-played into a name on a different subject. The shape cosine toward the masterpiece direction was **+0.332**, and the 6-axis mean correlation was +0.344. The contrast direction was −0.005, and free generation was −0.098. The unease axis correlation was +0.013, i.e. almost not reproduced, and the round-trip ceiling remained at about +0.33.

Source texts: Aozora Bunko (public-domain works by Edogawa Ranpo).

### EXP-C (demonstration of transfer into design, 2026-12-28)

1 new subject, 4 arms compared. Free generation +0.342 → designed first draft +0.491 → mechanical automatic revision +0.461 (monotonic-improvement gate: fail) → clean-sheet pinpoint revision **+0.679** (gate: pass).

### EXP-D (multi-genre demonstration of Protocol v2, 2026-12-28)

3 new tasks (sports / slice-of-life drama / hard science fiction). The writer and the subjects were held under identical conditions, and the free-generation arm was also given the same 12 scene headings as a control condition. Fidelity (basic 6-axis cos_z, final version vs free generation):

| Task | Free generation | Designed first draft | Final version | Monotonic-improvement gate |
|---|---|---|---|---|
| T1 Bicycle pursuit | +0.6649 | +0.7723 | **+0.8173** | Pass |
| T2 Bookbindery drama | +0.5725 | +0.7518 | **+0.7782** | Pass |
| T3 Orbital docking | +0.7155 | +0.8292 | **+0.8495** | Pass |

Per-task evaluation JSONs, design ledgers, and the drafts of each arm are included in `data/` and `code/tasks/`.

### Blind review by a third-party AI (2026-12-28)

A third-party AI with no context (the Gemini app, a fresh chat) was asked to review anonymized pairs of the designed version and the free-generation version; the designed version was chosen in **all 3 tasks**. This evidence, however, carries the following caveats. (1) The reviewer is of the same model family as the generating model. (2) A counter-pass with the A/B positions swapped has not been run. (3) The criteria the reviewer set for itself were "logical consistency" and "fit between theme and staging", not emotional effect itself.

## Quick Start

The runnable tool is `tool/vecname/`. Prerequisites:

- Python 3.10 or later
- A llama-server serving the measurement model at `http://127.0.0.1:8080` (the experiments used Muse-Glimmer-1.5-30B-heretic-v2 Q4_K_M)
- Dependencies: `pip install -r requirements.txt` (vecname itself also runs on the standard library alone; PyYAML is used only for YAML input)

```bash
cd tool/vecname
# Generate a name composition from the demo input (recommended default mode)
python run_vecname.py compose \
  -i examples/demo_observatory_story.json \
  -o runs/my_story \
  --mode soft_menu_audit

# Unit tests (offline mock validation, no server required)
python -m unittest discover -s tests -v
```

For the experiment pipeline (`code/`), see [code/README.md](code/README.md). The cross-task aggregation script `code/scripts/analyze_cross_task.py` can be re-run on the included data alone and regenerates results that agree with `data/cross_task_summary.json`.

## Related Work

This method integrates, as a protocol for black-box operation of a local LLM, known findings that sit at the intersection of the following research areas.

- **Quantification and control of emotional arcs in narrative**: Reagan et al. (2016) showed that the emotional trajectories of stories are dominated by a small number of basic shapes. Brahman & Chaturvedi (2020) controlled story generation with the protagonist's emotional arc as a target. The target-waveform ledger of this method belongs to this lineage.
- **Calibration of log probabilities and PMI scoring**: Zhao et al. (2021), "Calibrate Before Use", corrected the output bias of LLMs by subtracting the prior probabilities of an empty (null) input. The empty-context baseline subtraction of this method is mathematically the same idea, arrived at independently. Holtzman et al. (2021) used PMI-based scoring for the problem of surface form competition. G-Eval (Liu et al., 2023) obtained continuous scores as probability-weighted averages of output tokens.
- **Iterative refinement and its limits**: Self-Refine (Madaan et al., 2023) presented the loop of generation → feedback → revision, and Huang et al. (2023) pointed out the limits of self-correction without an external verifier (copy inertia and degradation). The clean-sheet revision + monotonic-improvement gate + logic auditing of this method are designed as countermeasures to these known failure patterns.
- **Control via reader-response trajectories**: ReaderScope (EMNLP 2026) uses reader-response trajectories calibrated from masterpieces as control signals during generation. The differences from this method are in the measurement means (behavioral PMI, not reader agents' self-reports), the stage of application (including element selection before writing), and the target (the design of name / composition).

The positioning of this method is not a claim of a new theoretical discovery. It is an engineering result: the findings above are integrated for black-box operation of a local LLM, known failure patterns (copy inertia, logical breakdown) are suppressed with gates and auditors, the method is implemented as a protocol, and it is presented together with its measured record.

## Limitations

- **(a) Goodhart risk**: It has not been proven that raising the instrument's fidelity (cos_z) is equivalent to interestingness for human readers. The more waveform agreement is pursued, the greater the risk of drifting toward stereotypical staging that the instrument responds to easily.
- **(b) Separation of measurement and generation / self-reference**: In the main EXP-D experiment, writing was done by an external agent (Gemini family) and measurement by the local model, kept separate; the included code (`code/`), however, has a single-client structure and does not reproduce this separation. Where the pipeline itself uses the local model for screening assistance or generation support, a self-reference remains in which the measured object and the generating subject are the same.
- **(c) False positives in the state-invariant audit (INV-04)**: Because the monotonicity of in-story numerical values is checked on a regular-expression basis, references to past values in flashback scenes, or quotations of reference values such as target values, can be misdetected as violations.
- **(d) Information loss from fixed-length excerpts**: Trajectory measurement compresses each scene into a fixed-length excerpt of 550 characters (first 40% / middle 30% / last 30%), so in long scenes, mid-scene dialogue and foreshadowing can fall out of the measurement.
- **(e) Validation scale**: The demonstration of Protocol v2 covers n=3 tasks only. A blind test by humans (including the author) has not been conducted, and whether the method affects human readers' emotional reception is unproven. What has been shown at this point is that the waveform can be moved as designed within the internal measurement space, and the scope of the third-party AI review described above.
- **(f) Weak axes and calibration limits**: The unease axis is weak (correlation +0.013 in EXP-B; recovered to +0.538 in EXP-C at present). Calibration of the extended 4 axes alone did not pass (ρ = 0.6905) and is operated as an integrated 10-axis set.

Falsification condition: If, in a human blind test, the designed versions are not significantly preferred over free generation, the "advantage in measurement space" of this method will be judged to have been unrelated to human reception, and the protocol will be redesigned.

## Advantages

Advantages over existing alternatives are listed only within the range backed by measurement.

- **The writer model can be used unmodified**: Fine-tuning such as LoRA changes the writer's weights, and entails per-subject training and changes that cannot be verified. This method touches neither the weights nor the internal activations. Throughout all experiments, the measured model was used only through a read-only API and was never modified.
- **Decision grounds remain as numbers**: With prompt trial-and-error, no record remains of why an element was chosen. In this method, the ΔM of each element, the trajectory fidelity, and the gate outcomes are recorded as numbers. This repository includes, for verification, the EXP-D per-task evaluation JSONs (`data/`), the design ledgers, per-arm drafts and telemetry (`code/tasks/`), and the measurement code (`code/`). Verification beyond the included scope (e.g. all intermediate artifacts of EXP-B) cannot be completed with this repository alone.
- **Elements can be selected, per element, before writing**: Evaluation by reader-agent self-reports or by classifiers is mainly post-hoc evaluation after writing. Counterfactual Δ screening measures the effect of including / excluding an element before writing, and selects on that basis. In EXP-C, designed elements showed positive Δ in 7/7 cases, and attenuation patterns showed negative Δ in 3/3 cases.
- **Measurement runs on a cheap local model**: Measurement is completed with short calls to a locally resident 30B-class model, with no dependence on large-scale APIs. All measurements were carried out in this configuration.
- **The ruler can be reused when the model is replaced**: Measurement is a black-box method that depends only on log probabilities, so it does not depend on the internal structure of a specific model. However, this is a design property of the method; reproducibility itself under a model swap has not been measured.

## Status / License

- Status: Research note (work in progress). Author: そらひびき (sorahibiki).
- All content in this repository (code and documentation) is provided under a single license: MITNC-1.1 (MIT + No Capture) — see [LICENSE](LICENSE).
