# Fixture Plan: a spike in the run

> A plan whose human probe needs the run's output and so belongs after the run.

**Goal:** Exercise the after-the-run lint rule.

## Tasks

### Task 1: the reader

Depends on: none
Shape: auto
Type: code-feature
Decisions: none

**Files (exclusive ownership):**
- Create: `src/a.py`

**Edge inputs:** none (fixture)

**Acceptance check:** `python3 -c 'import src.a'` exits 0 `[executed-check]`

### Task 2: the writer

Depends on: Task 1
Shape: auto
Type: code-feature
Decisions: none

**Files (exclusive ownership):**
- Create: `src/b.py`

**Edge inputs:** none (fixture)

**Acceptance check:** `python3 -c 'import src.b'` exits 0 `[executed-check]`

### Task 10: the Office Scripts spike

Depends on: none
Shape: human, runs the spike on the live workbook
Type: probe
Decisions: none

**Files (exclusive ownership):**
- Create: `docs/spike.md`

**Edge inputs:** none (fixture)

**Acceptance check:** `test -s docs/spike.md` exits 0 `[executed-check]`
