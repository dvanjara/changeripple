<!-- changeripple:report -->
## 🟢 ChangeRipple: low risk, 10 of 100

**1 symbol changed, 120 more affected, 40 tests to run.** Analysis confidence: **high**

### Impact map

```mermaid
flowchart LR
  subgraph g1["Feature#58; core"]
    n1["📝 changed: core"]:::changed
  end
  subgraph g2["Feature#58; feature 0 part0"]
    n2["🔥 affected: part01"]:::strong
    n3["❓ no test: part02"]:::untested
    n4["🔥 affected: part03"]:::strong
  end
  subgraph g3["Feature#58; feature 0 part20"]
    n6["🔥 affected: part201"]:::strong
  end
  subgraph g4["Feature#58; feature 1 part1"]
    n7["🔥 affected: part11"]:::strong
  end
  subgraph g5["Feature#58; feature 1 part21"]
    n8["🔥 affected: part211"]:::strong
  end
  subgraph g6["Feature#58; feature 10 part10"]
    n9["🔥 affected: part101"]:::strong
  end
  subgraph g7["Feature#58; feature 10 part30"]
    n10["🔥 affected: part301"]:::strong
  end
  subgraph g8["Feature#58; feature 11 part11"]
    n11["🔥 affected: part111"]:::strong
  end
  subgraph g9["Feature#58; feature 11 part31"]
    n12["🔥 affected: part311"]:::strong
  end
  subgraph g10["Feature#58; feature 12 part12"]
    n13["🔥 affected: part121"]:::strong
  end
  subgraph g11["Feature#58; feature 12 part32"]
    n14["🔥 affected: part321"]:::strong
  end
  subgraph g12["Feature#58; feature 13 part13"]
    n15["🔥 affected: part131"]:::strong
  end
  subgraph g13["Tests"]
    n5["🧪 test: part04"]:::test
  end
  n1 --> n2
  n2 -.-> n3
  n3 --> n4
  n4 -.-> n5
  n1 --> n6
  n1 --> n7
  n1 --> n8
  n1 --> n9
  n1 --> n10
  n1 --> n11
  n1 --> n12
  n1 --> n13
  n1 --> n14
  n1 --> n15
  classDef changed fill:#0969da,stroke:#54aeff,color:#ffffff
  classDef strong fill:#b62324,stroke:#ff8182,color:#ffffff
  classDef weaker fill:#8a5a00,stroke:#d4a72c,color:#ffffff
  classDef untested fill:#6e40c9,stroke:#c297ff,color:#ffffff,stroke-width:3px,stroke-dasharray:6 4
  classDef test fill:#1a7f37,stroke:#4ac26b,color:#ffffff
```

<sub>Arrows show how the change spreads, from changed code to the code and tests that use it. A dotted arrow is a less certain link. 15 of 161 shown.</sub>

### Main reasons for the score

- **reach, 2 of 25:** 1 symbol

### Tests to run, strongest first (40)

| Test | Why | Strength |
| --- | --- | --- |
| [`f0/part0.py#part04`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f0/part0.py#L4) | depends on the change | 0.50 |
| [`f1/part1.py#part14`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f1/part1.py#L4) | depends on the change | 0.50 |
| [`f2/part2.py#part24`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f2/part2.py#L4) | depends on the change | 0.50 |
| [`f3/part3.py#part34`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f3/part3.py#L4) | depends on the change | 0.50 |
| [`f4/part4.py#part44`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f4/part4.py#L4) | depends on the change | 0.50 |
| [`f5/part5.py#part54`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f5/part5.py#L4) | depends on the change | 0.50 |
| [`f6/part6.py#part64`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f6/part6.py#L4) | depends on the change | 0.50 |
| [`f7/part7.py#part74`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f7/part7.py#L4) | depends on the change | 0.50 |
| [`f8/part8.py#part84`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f8/part8.py#L4) | depends on the change | 0.50 |
| [`f9/part9.py#part94`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f9/part9.py#L4) | depends on the change | 0.50 |

… and 30 more; the ChangeRipple check lists them.

Run in the top folder:

```sh
pytest f0/part0.py f1/part1.py f2/part2.py f3/part3.py f4/part4.py f5/part5.py f6/part6.py f7/part7.py f8/part8.py f9/part9.py f10/part10.py f11/part11.py f12/part12.py f13/part13.py f14/part14.py
```

25 test files are not in these commands.

<details><summary><b>Risk breakdown (10 of 100)</b></summary>

| Factor | Points | Evidence |
| --- | --- | --- |
| reach | `█░░░░░░░░░ 2/25` | 1 symbol |

</details>

<details><summary><b>Feature overview</b></summary>

```mermaid
flowchart LR
  f1["core: 📝 changed"]:::changed
  f2["feature 0 part0: 3 affected"]:::weaker
  f3["feature 0 part20: 3 affected"]:::weaker
  f4["feature 1 part1: 3 affected"]:::weaker
  f5["feature 1 part21: 3 affected"]:::weaker
  f6["feature 10 part10: 3 affected"]:::weaker
  f7["feature 10 part30: 3 affected"]:::weaker
  f8["feature 11 part11: 3 affected"]:::weaker
  f9["feature 11 part31: 3 affected"]:::weaker
  f10["feature 12 part12: 3 affected"]:::weaker
  f11["feature 12 part32: 3 affected"]:::weaker
  f12["feature 13 part13: 3 affected"]:::weaker
  f1 --> f2
  f1 --> f3
  f1 --> f4
  f1 --> f5
  f1 --> f6
  f1 --> f7
  f1 --> f8
  f1 --> f9
  f1 --> f10
  f1 --> f11
  f1 --> f12
  more["and 29 more features"]
  classDef changed fill:#0969da,stroke:#54aeff,color:#ffffff
  classDef weaker fill:#8a5a00,stroke:#d4a72c,color:#ffffff
```

</details>

<details><summary><b>Changed and affected code (121)</b></summary>

| Code | What | Strength | How the change gets there |
| --- | --- | --- | --- |
| [`app/core.py#core`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/app/core.py#L3) | body changed |  |  |
| [`f0/part0.py#part01`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f0/part0.py#L1) | affected function | 0.90 | `core → part01` |
| [`f0/part20.py#part201`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f0/part20.py#L1) | affected function | 0.90 | `core → part201` |
| [`f1/part1.py#part11`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f1/part1.py#L1) | affected function | 0.90 | `core → part11` |
| [`f1/part21.py#part211`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f1/part21.py#L1) | affected function | 0.90 | `core → part211` |
| [`f10/part10.py#part101`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f10/part10.py#L1) | affected function | 0.90 | `core → part101` |
| [`f10/part30.py#part301`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f10/part30.py#L1) | affected function | 0.90 | `core → part301` |
| [`f11/part11.py#part111`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f11/part11.py#L1) | affected function | 0.90 | `core → part111` |
| [`f11/part31.py#part311`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f11/part31.py#L1) | affected function | 0.90 | `core → part311` |
| [`f12/part12.py#part121`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f12/part12.py#L1) | affected function | 0.90 | `core → part121` |

… and 111 more; the ChangeRipple check lists them.

</details>

<details><summary><b>Affected code that no test reaches (40)</b></summary>

- [`f0/part0.py#part02`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f0/part0.py#L2)
- [`f1/part1.py#part12`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f1/part1.py#L2)
- [`f2/part2.py#part22`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f2/part2.py#L2)
- [`f3/part3.py#part32`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f3/part3.py#L2)
- [`f4/part4.py#part42`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f4/part4.py#L2)
- [`f5/part5.py#part52`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f5/part5.py#L2)
- [`f6/part6.py#part62`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f6/part6.py#L2)
- [`f7/part7.py#part72`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f7/part7.py#L2)
- [`f8/part8.py#part82`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f8/part8.py#L2)
- [`f9/part9.py#part92`](https://github.com/o/r/blob/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/f9/part9.py#L2)

… and 30 more; the ChangeRipple check lists them.

</details>

<sub>Compared bbbbbbbbbb with aaaaaaaaaa. Scoring version 1. The score is a rule-based summary, not a probability. This check never blocks a merge.</sub>
<sub>Was this report useful? React with 👍 or 👎.</sub>
