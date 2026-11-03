# Fixture Plan: human leaf

> A plan whose human leaf runs after every auto unit, with an After the run list.

**Goal:** Exercise the human-leaf order, the checkpoint places, and the After the run section.

## Decision log

| ID  | Decision                    | Source  |
| --- | --------------------------- | ------- |
| D1  | The release ships in steps. | default |

## Human checkpoints

- H1, before wave 4: approve the release notes.
- H2, before unit 3: confirm the signing key.

## After the run

- AR1, on #20: check the dashboard once real data lands,
  then post the counts.

- AR2, rerun the import on the live tenant.

## Tasks

### Task 1: the core

Depends on: none
Shape: auto
Type: code-feature
Decisions: D1

**Files (exclusive ownership):**
- Create: `src/core.py`

**Edge inputs:** none (fixture)

**Acceptance check:** `python3 -c 'import src.core'` exits 0 `[executed-check]`

### Task 2: the release notes

Depends on: none
Shape: human, publishes the release notes
Type: docs
Decisions: D1

**Files (exclusive ownership):**
- Create: `docs/notes.md`

**Edge inputs:** none (fixture)

**Acceptance check:** `test -s docs/notes.md` exits 0 `[executed-check]`

### Task 3: the second module

Depends on: Task 1
Shape: auto
Type: code-feature
Decisions: D1

**Files (exclusive ownership):**
- Create: `src/three.py`

**Edge inputs:** none (fixture)

**Acceptance check:** `python3 -c 'import src.three'` exits 0 `[executed-check]`

### Task 4: the third module

Depends on: Task 3, Task 5
Shape: auto
Type: code-feature
Decisions: D1

**Files (exclusive ownership):**
- Create: `src/four.py`

**Edge inputs:** none (fixture)

**Acceptance check:** `python3 -c 'import src.four'` exits 0 `[executed-check]`

### Task 5: the signed build

Depends on: Task 1
Shape: human, signs the build
Type: docs
Decisions: D1

**Files (exclusive ownership):**
- Create: `keys/sign.txt`

**Edge inputs:** none (fixture)

**Acceptance check:** `test -s keys/sign.txt` exits 0 `[executed-check]`
