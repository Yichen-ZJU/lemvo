# Recorded teaching run: blurred handwritten digits

This is a **recording of a real Codex run on 2026-11-30**, taking 365.26 seconds in its original environment. The files are not a pretend live event stream. import-example copies them into local history; playback does not call a model.

The original run downloaded UCI Optical Recognition of Handwritten Digits, used 3,823 source training rows with a 20% development split, and evaluated on the separate 1,797-row official test file. Inputs are 64 pooled block-count features, reshaped to 8×8. Blur is synthetic Gaussian smoothing of those features.

A clean-trained RBF SVM had 90.26% accuracy on the final sigma=0.8 test condition. The selected multiscale augmentation had 93.77%. The findings record the trade-off: single-scale augmentation was better at nominal development blur, whereas multiscale had a higher mean over three development blur strengths. This demonstrates development-led method selection, not a new algorithm or camera-image robustness.

## Files and provenance

- research-events.jsonl: actual step events.
- sources.json: recorded literature and dataset reading scope.
- data-summary.json: actual download and sample metadata.
- results.json, findings.md: recorded results and explanation.
- comparison.png, examples.png: generated figures, with English labels.
- run_experiment.py, outer_trial.py, compare_dev.py: model-generated code.
- example-info.json: minimal metadata without original host/session credentials.

Author-specific absolute paths in text were replaced with portable paths. Raw CLI transcripts, account configuration, access tokens and private installation files are not included. The dataset archive is not bundled.

Sources: [UCI dataset](https://archive.ics.uci.edu/dataset/80/optical%2Brecognition%2Bof%2Bhandwritten%2Bdigits), Alpaydin and Kaynak; [Simard, Steinkraus and Platt (2003)](https://www.microsoft.com/en-us/research/publication/best-practices-for-convolutional-neural-networks-applied-to-visual-document-analysis/). The SVM/blur experiment is inspired by augmentation practice, not a faithful replication of that paper's CNN/elastic-distortion experiments.

## Reproduce the recorded fixed code

After installing dependencies, use the demo environment's Python:

~~~bash
"$HOME/.local/share/lemvo-demonstration/venv/bin/python" \
  demonstration/example/reproduce.py --output-dir "$HOME/lemvo-blur-reproduction"
~~~

The directory must be new or empty. The helper downloads UCI data, extracts only the two specified files, copies the fixed code and runs it. It invokes no model. Package versions can affect results; compare with the recorded results instead of assuming exact cross-version equality.
