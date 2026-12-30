# Decisions

What we chose and why. Add new decisions here. When one changes, update it and say what replaced it.

Last updated: 2026-12-30

## Making the model

| Decision | Why |
|---|---|
| GPT writes **CAD code (OpenSCAD)**. It does not generate meshes. | Sizes are exact, edits are predictable, and errors can go back to GPT. Organic shapes such as figurines would need a mesh tool, which we are not building for now. |
| **STL in millimetres** is the file passed from design to slicing. | Slicers read it, and we need only the shape. `model.scad` is the source to keep, because the STL can be rebuilt from it. |
| Every edit makes a **new version**, and nothing is overwritten. | We can go back, compare, and see what was approved. |
| **Changing a size** rebuilds locally. **Asking for a change** sends the existing code to GPT. | Size changes cost nothing. GPT is used only when the design itself changes. |
| GPT gets **3 tries in total** for a request. | Most code errors can be repaired, and the limit caps the cost. |
| A part must be solid, have no unexpected loose pieces, fit the printer and not extend below the bed before it can be **approved**. A size that differs from GPT's description is only a warning. | The first group cannot print correctly. The size difference may be fine, so a person decides. |

## Extra parts and assembly

- **Off by default.** GPT is told up front to design something that needs only what comes off the printer, or to ask before writing code. A design that still needs screws, glue or tools goes back for a redesign.
- Pieces that slide, drop or snap together **by hand** are not assembly. A box with a sliding lid is always allowed.
- Edits start with the setting of the version they change. Versions saved before this setting existed start with it on.

## GPT and the system prompt

- **The user picks the model.** The list comes from the models their key can use.
- **The system prompt is a file in the repo**, [`system_prompt.md`](plugin/octoprint_ai/prompts/system_prompt.md), so that changes to it are reviewed like code. It can also be edited in Settings to try something on one instance.
- **Nothing is added to the prompt out of sight.** Settings that change per request are filled into names such as `{assembly_allowed}` and `{scale_percent}`.
- The page shows an **estimated cost**. When a cost cannot be known, it says so and does not guess.

## Keys and safety

- **Each person uses their own OpenAI key**, saved in Settings → AI Print, with a spending limit. This is the recommended setup. A GitHub secret cannot supply keys to OctoPrint on our computers, because only GitHub Actions can read it.
- The key never goes back to the browser. OctoPrint stores it as plain text in its config file, so **backups contain it**.
- **The plugin calls GPT, and the worker does not.** The worker runs AI-written code, so it has no key and no internet, a read-only disk, and time, memory and CPU limits.
- **Nothing prints without a person approving it.**

## Working together

- Each person runs their own OctoPrint in Docker from this repo.
- Changes go on a branch and through a pull request to `main`.
- **Automated tests never call OpenAI.** They use saved or fake replies, so they are free and give the same result every time. The quality of real designs is measured separately (see [PLAN.md](PLAN.md)).
