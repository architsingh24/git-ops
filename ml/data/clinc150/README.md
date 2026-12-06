# CLINC150

`data_full.json` is the CLINC150 intent dataset, unchanged, from
https://github.com/clinc/oos-eval (file `data/data_full.json`).

> Stefan Larson, Anish Mahendran, Joseph J. Peper, Christopher Clarke, Andrew Lee,
> Parker Hill, Jonathan K. Kummerfeld, Kevin Leach, Michael A. Laurenzano,
> Lingjia Tang and Jason Mars. *An Evaluation Dataset for Intent Classification
> and Out-of-Scope Prediction.* EMNLP-IJCNLP 2019.

Licensed under Creative Commons Attribution 3.0 (see `LICENSE`).

This project samples its **training** split (`ml/build_dataset.py`) to teach the
intent model what isn't a GitHub request, and uses its **test** split
(`ml/train.py`) to measure that. All sentences are labelled `chat`.
