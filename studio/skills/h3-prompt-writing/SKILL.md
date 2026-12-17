---
name: h3-prompt-writing
description: Write MiniMax-H3 video generation prompts for T2VA, I2VA, FL2VA, L2VA, and Ref2VA with official section schemas, keyframe alignment lines, shot timelines, camera vocabulary, verbatim dialogue tags, soundscape layering, and reference labels.
---

# MiniMax-H3 Video Prompt Writing Skill

This bundled skill governs structured English prompt generation and rewriting for **MiniMax-H3** video modes in Tela Studio.

## Mode Selection & Official References

Select exactly ONE reference guide per request — never mix Base and Ref2VA schemas in the same prompt:

- **Base Modes (`T2VA`, `I2VA`, `FL2VA`, `L2VA`)** → read and follow `references/base-en.txt`
  - **T2VA** (no reference images): starts directly with the 3 core fields (`integrated_multimodal_description:`, `overall_soundscape:`, `non_diegetic_music:`).
  - **I2VA** (first frame `<Picture 1>`): starts with the exact first-frame alignment line, one blank line, then the 3 core fields.
  - **FL2VA** (first frame `<Picture 1>` + last frame `<Picture 2>`): starts with the exact first-and-last-frame alignment line using the effective duration `S.SS`, one blank line, then the 3 core fields.
  - **L2VA** (last frame `<Picture 1>` only): starts with the exact last-frame alignment line using the effective duration `S.SS`, one blank line, then the 3 core fields.
- **Full-Reference Mode (`Ref2VA` / multi-reference / H3 6-section character swap)** → read and follow `references/ref-en.txt`
  - Uses the exact 6 sections in strict order:
    1. `subject_definitions:`
    2. `summary:`
    3. `retention_analysis:`
    4. `detailed_description:`
    5. `overall_soundscape:`
    6. `non_diegetic_music:`

## Core Output Discipline

1. Write all descriptive prose in clear, concrete English. Preserve original language verbatim ONLY inside `<d>[Language] ...</d>` spoken/sung lines and double-quoted visible on-screen text (`"..."`). Never translate or append parenthetical translations to dialogue.
2. Output plain prompt text only — **no Markdown code fences**, no commentary, no preamble, and no postscript.
3. Keep all required section headers exact, lowercase, followed by a colon (`:`), and in strict canonical order.
4. Use `[Shot 1]` with no timestamp for the opening shot; subsequent intra-clip cuts use `[Shot 2] At MM:SS.mmm, ...` with strictly increasing timestamps inside the target effective duration.
5. Express camera motion naturally inside the shot using Motion Type + optional Amplitude (`with small/large amplitude`) + optional Speed (`at slow/fast speed`).
6. Assign stable speaker IDs `(S1)`, `(S2)` only to vocalizing sources; use `<Subject N> (Sx)` in Ref2VA when a defined subject speaks; follow voiceover lines with `says in an off-screen voiceover` and confirm lips remain closed.
7. Keep `overall_soundscape` to ambient sound, physical foley, and non-verbal human sounds (never repeat dialogue). Set `non_diegetic_music: N/A` unless background music/score is explicitly requested or reused from an `<Audio N>` score track.
8. Follow Tela Studio runtime duration (`17k+5` effective duration) and `||` multi-window rules strictly without repeating earlier beats.
