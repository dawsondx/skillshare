# Zoom judgment

Return to [SKILL.en.md](../SKILL.en.md). Keep the subject readable without distracting movement. **Keep automatic zoom and click ripples enabled by default**—focus on making zoom placement, scale, and pacing smooth and accurate rather than disabling auto-zoom wholesale. Zoom toward local details being explained; stay wide for overviews and page switches.

Read all `utterances`, then `activity` for clicks/typing/scrolling, then existing `zooms` and their `origin`.

| Situation | Treatment |
| --- | --- |
| Interactive controls (buttons, settings, forms, menus) | Click-following `mode: auto`, prefer `1.15–1.28×` for standard windows, keeping click ripples visible so viewers see where actions land. |
| Small text, errors, code, terminals, or numbers | Fixed `mode: manual`, center `target` on the content, `1.25–1.40×` as needed for legibility; locate with `frame --text`. |
| Speech and cursor refer to different regions | Target the subject of the explanation, not the mouse. |
| Sustained focus on one region | Hold smoothly until the point finishes, then pull back to `1.0×` full view for orientation. |

- **Do not zoom on page switches, tab changes, or navigation link clicks**: zooming in and back out right as the whole view changes creates jarring motion; hold a steady `1.0×` frame across full-page transitions (`oilstudio idle --submit` automatically suppresses click zooms that trigger full-page changes).
- **Keep magnification readable without clipping related context**: if a zoom cuts off the heading, control, or paired context being discussed, adjust `target`, lower the zoom level, or pull back to `1.0×`. Scale depends on source resolution and text legibility—keep standard UI showcases around `1.15–1.30×`, while dense code or tiny errors prioritize legibility (`1.25–1.40×`).
- **Pace holds and overview gaps naturally**: avoid brief flash zooms (keep holds at least `1.5` seconds). Standard UI steps typically hold `1.5–3.5` seconds before returning to `1.0×` for at least `1.8` seconds; code walkthroughs or multi-field forms can stay focused until that local task finishes. Keep openings and closings unzoomed when practical.
- **Keep click ripples enabled by default**: leave `pointerClickVisible: true` for interactive workflows; disable ripples or use pointer hover only when explicitly requested or when narrating purely static screens with no interaction.
- Stay wide for overviews, centered large modals, continuous scrolling, or window dragging.
- Merge consecutive clicks within the same local region (`< 0.9s` apart) into one smooth zoom; separate jumps across distant regions with a `1.0×` overview beat instead of whipping the camera across the screen.
- Start about `0.3–0.5` seconds before the subject is mentioned; pull out after the explanation. Default to `smooth`; use `instant` only for deliberate emphasis.

`origin: user` means the user adjusted it: do not change it without a request. For a clear problem, propose the change for unchecked review. `origin: recorded` zooms may be refined, merged, or pruned (such as removing redundant page-switch bounces). Ignore wholly invisible zooms; zooms spanning deleted sections are normal, so judge their retained output.

Write one `reason` per change explaining what becomes clearer or why refining/removing it helps. Inspect the raw uncropped frame with `frame --zoom none --text` before choosing a new target; add `--composed` (`frame --zoom none --composed`, or fall back to plain `frame` on older CLIs) to inspect the cropped, styled output at `1.0×`. Viewing without `--zoom none` before approval shows the current zoom, not the proposed one.
