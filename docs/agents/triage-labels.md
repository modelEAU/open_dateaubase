# Triage Labels

The skills speak in terms of five canonical triage roles. This file maps those roles to the label strings used in this repo, and adds the labels the night-shift workflow uses.

| Label in mattpocock/skills | Label in our tracker | Meaning                                                 |
| -------------------------- | -------------------- | ------------------------------------------------------- |
| `needs-triage`             | `needs-triage`       | Maintainer needs to evaluate this issue                 |
| `needs-info`               | `needs-info`         | Waiting on JD: an agent asked questions in a comment    |
| `ready-for-agent`          | `ready-for-agent`    | Fully specified, ready for an AFK agent                 |
| `ready-for-human`          | `ready-for-human`    | Requires human implementation                           |
| `wontfix`                  | `wontfix`            | Will not be actioned                                    |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

## Workflow labels

| Label           | Who sets it        | Meaning                                                            |
| --------------- | ------------------ | ------------------------------------------------------------------ |
| `tonight`       | JD only            | Queued for tonight's night-shift run                               |
| `agent-working` | the running agent  | Claimed by a run in progress; no second run starts on it           |

Wayfinder maps and tickets also carry `wayfinder:map` or `wayfinder:<type>` (`research`, `prototype`, `grilling`, `task`). A wayfinder ticket may additionally carry `needs-info`, `ready-for-agent` and `tonight`, since the night shift drives grilling tickets through comment threads.
