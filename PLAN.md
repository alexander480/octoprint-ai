# Plan

Goal: describe a part, get a 3D model, approve it, and print it from OctoPrint. The reasons behind our choices are in [DECISIONS.md](DECISIONS.md).

Last updated: 2026-12-30

## Steps and files

| # | Step | What happens | Files | Status |
|---|---|---|---|---|
| 1 | Prompt | Type or say what to print | `prompt.txt` | Done |
| 2 | Generate | GPT writes the CAD code, or asks a question | `model.scad` | Done |
| 3 | Build | The worker turns the code into a model | `model.stl` | Done |
| 4 | Check | Solid, no loose pieces, fits the printer | `report.json` | Done |
| 5 | Preview | View in 3D, edit, approve | `version.json` | Done |
| 6 | **Slice** | Turn the approved STL into printer instructions | `model.gcode` | **Next** |
| 7 | Print | Confirm the bed is clear, then OctoPrint prints it | OctoPrint print history | Later |

"Done" means built, tested with a fake GPT, and merged. **It has not been tried with a real OpenAI key yet.**

## Before slicing: try real designs

- [ ] Save a real key and design the sliding-lid box, then the door hook.
- [ ] Check that GPT follows the rule about extra parts and that the sizes are right.
- [ ] Run 10 to 20 fixed prompts and record a pass rate, such as "14 of 20". Repeat them whenever the system prompt or default model changes. Score each one on: builds, passes the checks, matches the requested size, and looks like what was asked.

## Next: slicing

The proposal, not yet built:

- [ ] Add a slicer to the worker container. PrusaSlicer's command line is the current choice.
- [ ] Allow slicing only for an **approved** version.
- [ ] Save `model.gcode` with that version, along with the settings used.
- [ ] Show the estimated print time and filament.
- [ ] Show slicer errors and warnings in plain words.
- [ ] Add the G-code to OctoPrint's files, without starting a print.
- [ ] Test it on OctoPrint's virtual printer.

### To decide first

1. **Which printer and filament?** Slicing needs the exact printer model, nozzle size and filament. G-code made for one printer should not be used on another.
2. **Where do the slicer settings come from?** Either export a profile that already prints well from the slicer we use now, or start from a built-in one. Exporting is safer.
3. **Which options go on the page?** Suggestion: quality, infill and supports, with everything else in the profile.
4. **Where does the worker run for the real printer?** The plan so far is on a PC, because CAD and slicing are heavy for a Raspberry Pi. The PC would then need to be on, and the connection to the Pi would need to be secured.

## Later: printing

- [ ] A "bed is clear" confirmation before every print. Never start one automatically.
- [ ] Install the plugin on the Raspberry Pi and connect it to the worker.
- [ ] First real test prints, with someone watching.

## Known gaps

- The AI Print page has no automated tests. We check it by hand in a browser.
- Voice was tested with a simulated microphone only. Browsers allow the microphone only on `localhost`, `127.0.0.1` or HTTPS, so it will not work on the Pi over plain HTTP.
- The checks cannot tell whether a part looks right or is strong enough. That is why a person approves it.

## Ideas, not planned

- A GitHub job, started by hand, that runs the fixed prompts through real GPT. It would need its own key with a small budget, stored as a GitHub secret.
- Mesh generation for organic shapes.
