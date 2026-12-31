<!-- changeripple:report -->
## ⚪ ChangeRipple: score 10 of 100, but low confidence

**1 symbol changed, 3 more affected, 1 test to run.** Analysis confidence: **low** (unresolved references: 9)

> [!WARNING]
> **Low confidence:** much of this change couldn't be analysed.
>
> **Sensitive files changed, not read:** `.env`
>
> **Hidden characters, which can disguise what code does:** U+202E in `a.py`, line 2

### Impact map

```mermaid
flowchart LR
  subgraph g1["Feature#58; core"]
    n1["📝 changed: core"]:::changed
  end
  subgraph g2["Feature#58; feature 0 cart"]
    n2["🔥 affected: cart1"]:::strong
    n3["❓ no test: cart2"]:::untested
    n4["🔥 affected: cart3"]:::strong
  end
  subgraph g3["Tests"]
    n5["🧪 test: cart4"]:::test
  end
  n1 --> n2
  n2 -.-> n3
  n3 --> n4
  n4 -.-> n5
  classDef changed fill:#0969da,stroke:#54aeff,color:#ffffff
  classDef strong fill:#b62324,stroke:#ff8182,color:#ffffff
  classDef weaker fill:#8a5a00,stroke:#d4a72c,color:#ffffff
  classDef untested fill:#6e40c9,stroke:#c297ff,color:#ffffff,stroke-width:3px,stroke-dasharray:6 4
  classDef test fill:#1a7f37,stroke:#4ac26b,color:#ffffff
```

<sub>Arrows show how the change spreads, from changed code to the code and tests that use it. A dotted arrow is a less certain link. 5 of 5 shown.</sub>

### Main reasons for the score

- **reach, 2 of 25:** 1 symbol

### Tests to run, strongest first (1)

| Test | Why | Strength |
| --- | --- | --- |
| [`f0/cart.py#cart4`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f0/cart.py#L4) | depends on the change | 0.50 |

Run in the top folder:

```sh
pytest f0/cart.py
```

<details><summary><b>Risk breakdown (10 of 100)</b></summary>

| Factor | Points | Evidence |
| --- | --- | --- |
| reach | `█░░░░░░░░░ 2/25` | 1 symbol |

</details>

<details><summary><b>Changed and affected code (4)</b></summary>

| Code | What | Strength | How the change gets there |
| --- | --- | --- | --- |
| [`app/core.py#core`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/app/core.py#L3) | body changed |  |  |
| [`f0/cart.py#cart1`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f0/cart.py#L1) | affected function | 0.90 | `core → cart1` |
| [`f0/cart.py#cart2`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f0/cart.py#L2) | affected route | 0.81 | `core → cart1 → cart2` |
| [`f0/cart.py#cart3`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f0/cart.py#L3) | affected page | 0.73 | `core → cart1 → cart2 → cart3` |

</details>

<details><summary><b>Affected code that no test reaches (1)</b></summary>

- [`f0/cart.py#cart2`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f0/cart.py#L2)

</details>

<sub>Compared bbbbbbbbbb with aaaaaaaaaa. Scoring version 1. The score is a rule-based summary, not a probability. This check never blocks a merge.</sub>
<sub>Was this report useful? React with 👍 or 👎.</sub>
