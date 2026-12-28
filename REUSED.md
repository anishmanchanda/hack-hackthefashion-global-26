# Reused code

| From | Original | Here | What changed |
|---|---|---|---|
| Paper Trail (built for Automate India 2026) | `agent/guard.py`: the `Decision` dataclass | `mirror/checks.py` | Outcomes are now matches, changed and unsure. Added the measured value, limits and image mark. |

Everything else was written for this project.

An early local version of `mirror/clothsy.py` adapted about 30 lines (a rate limiter and a retry loop) from another project, op-5. They were removed before publication and rewritten from Clothsy's own error and rate-limit documentation. None of that code is in this repository.
