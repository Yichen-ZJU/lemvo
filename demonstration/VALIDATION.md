# Validation of the portable demonstration package

Date: 2026-12-01.

## Completed checks

- **9/9 HTTP and worker test scenarios passed** in tests/test_demo.py. They use a fake CLI with real subprocesses and HTTP requests, not a real model.
- **14/14 installation/replay checks passed**, including an install prefix containing spaces, CLI help/status, no automatic model call, importing the packaged recording, authenticated history/results/PNG reads, and stopping the service while preserving artifacts.
- **8/8 installer boundary checks passed**, covering reinstallation/version retention, invalid Python, protection of an unrelated launcher and refusal of a recursive install destination.
- A full isolated installation with scientific dependencies completed successfully.
- The recorded fixed CPU experiment was rerun in that new environment after a fresh UCI archive download (591,292 bytes). Its held-out results matched the recording: baseline 90.261547%, multiscale 93.767390%, n=1,797. This does not imply exact reproducibility under every package/platform version.

The HTTP tests cover Bearer authentication, same-origin POST, idle refresh without a model call, successful execution, concurrent request deduplication, failed CLI execution, partial result JSON, artifact path and symlink boundaries, unexpected native event shapes, service restart without redispatch, keeping research alive when the web service stops, and failure to bind an occupied port.

## What was and was not tested with a real model

The included recording is from a real Codex run on 2026-11-30, approximately six minutes, with literature access, data download, method iterations and final artifacts. The original page and its complete 13-event playback were inspected in a browser.

The newly portable package was tested with an isolated fake CLI and with a real fixed-code CPU reproduction. No additional live model run was made solely to validate this packaging change. Authentication, provider availability, live search access and a fresh research outcome on a recipient's machine remain part of that recipient's deployment acceptance.

Replaying an imported example demonstrates the page and existing evidence. It must not be presented as research newly executed on the recipient's server.

## Isolation

The package is optional and self-contained. It does not replace installed Lemvo skills or controllers. Development, installation checks, replay tests and CPU reproduction used separate directories; existing training processes and the original presentation service were left running.
