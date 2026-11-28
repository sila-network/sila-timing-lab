# S-8 AMD64 diagnostic 2, factorial (2026-11-28): NOT S-8 evidence

## Setup
- **Server:** the same as diagnostic 1 (`b450a1ec`, AMD EPYC 4245P), reinstalled, with the same machine preparation (SMT off, CPU 2 reserved, IRQs moved, boost disabled and verified).
- **Code:** `diag/factor_diag_test.go` in a copy of SILA `afea896`, pooled-crop statistic, 1,000,000 samples per measurement, 5 repetitions. It uses the official structure: test (a,b then b,a) and control (c,b then b,c).
- **Variants**, with their order rotated in every repetition:
  - **D:** official harness;
  - **A:** result buffers allocated before sampling;
  - **B:** both classes in one array, branchless;
  - **C:** A + B + random order of the two halves.

## Result (`summary.txt`)
All four variants are clean for Sign and for PublicKey: no test or control run beyond 4.5, and the largest half is 2.9.

**The official variant D is clean too.** The anomaly of run 4 (10 of 10 controls) and of diagnostic 1 (6 of 6, at one position) did **not** reproduce in this sequence.

## Conclusion, stated with its limits
- The PublicKey control anomaly is a property of the **harness in a given process history**. It appears at a reproducible position of one sequence (run 4, diagnostic 1) and not in another (this run). It is **not** tied to the secret values, and not to a fixed address of the key arrays (diagnostic 1, ctlrev).
- The exact microarchitectural mechanism is **not identified**. These data cannot attribute it to one factor (branch on the class, class-specific arrays, result-buffer growth, or fixed order), because the baseline D did not show it here.
- Variant C removes **every** class-specific element of the harness by construction:
  - one array at random slots;
  - an index instead of a branch;
  - result buffers allocated beforehand;
  - a random order of the two halves.

  Only the secret value differs between the classes. Its power equals the official harness for injected leaks down to about 1.5 % (lab, 20 of 20 for both).

Copyright 2026 Ahmed Ibrahim; Apache-2.0.
