# OctoPrint AI development

Both developers can run the same pinned OctoPrint image on their own computer. Each checkout has its own local OctoPrint account, settings, and uploads in a Docker volume.

## First run

1. Start Docker Desktop or Docker Engine with Docker Compose v2 or newer.
2. Clone the repository and start OctoPrint.

   ```sh
   git clone https://github.com/alexander480/octoprint-ai.git
   cd octoprint-ai
   docker compose up -d --build
   ```

3. Open [OctoPrint](http://127.0.0.1:8088), finish the setup wizard, and create your own local admin account.
4. Open **Settings → Virtual Printer**, enable it, and save. In the Connection panel select **VIRTUAL** as the serial port and click **Connect**. Refresh the page if the port list does not update.
5. Run `docker compose logs octoprint` and look for **OctoPrint AI development plugin is running**.

If port 8088 is busy, add `OCTOPRINT_PORT=8089` to a local `.env` file, rerun `docker compose up -d --build`, and use port 8089.

## AI Print

The **AI Print** tab turns a description into a 3D model:

1. In **Settings → AI Print**, save an OpenAI API key. Use a separate key with a spending limit.
2. Open the **AI Print** tab, pick a model, and type or say what you want to print.
3. GPT writes OpenSCAD code. The worker builds an STL from it and checks that it is solid, has no loose parts, and fits the printer. Problems go back to GPT, up to three tries in total.
4. Ask for a change in words, or use the sliders, exact size inputs, and overall scale to rebuild locally. Each rebuild is saved as a new version and makes no OpenAI request.
5. Approve a version and choose **Open in Slicer**, or download its STL or OpenSCAD code.

**Assembly.** AI Print prefers parts that work as printed. Check **Allow extra parts or assembly** when your request can use hardware, adhesive, or pieces that need tools to join. Printed pieces that slide or snap together by hand are always allowed. When it is off, GPT is told to design without them or ask first, and a design that still needs them is sent back. Edits start with the setting of the version they change. Versions list any required supplies and assembly.

**Generation cost.** AI Print shows the token usage and estimated USD for each AI request, including automatic repair attempts. Estimates use [published standard OpenAI API rates](https://developers.openai.com/api/docs/pricing) for supported models. Model rates can change, and actual account charges can differ. Clarification requests show their own usage.

**The key.** Only the OctoPrint server uses it, and it is never sent back to the browser. OctoPrint stores it as plain text in its config file, so OctoPrint backups contain it too. Do not share those backups.

**The system prompt** is [`plugin/octoprint_ai/prompts/system_prompt.md`](plugin/octoprint_ai/prompts/system_prompt.md). Edit that file to change it for everyone, or edit it in **Settings → AI Print** to try something on your own instance. Clearing the text there goes back to the file. Keep `{assembly_allowed}` and `{scale_percent}` in an edited prompt, because they carry the settings of each request.

**Voice** needs a browser microphone, which browsers only allow on `localhost`, `127.0.0.1`, or HTTPS.

**The worker** runs the generated code in its own container, with no internet access and without the key.

## Slicer

Open **Slicer** from the OctoPrint tabs (check the overflow menu on narrow screens), or use **Slicer profiles** in AI Print. If upgrading an existing checkout, rebuild the worker with `docker compose up -d --build` and run `docker compose restart octoprint` while idle. Reload the page.

1. Choose your printer model, nozzle variant and filament, or select a saved profile. Slicer uses your choices for slicing. AI Print's design checks and OctoPrint's own print-volume checks still use the OctoPrint printer profile.
2. Review the recommended quality. PrusaSlicer supplies compatible print and material presets, including machine-specific start and end instructions. The recommendation favors everyday settings near half the nozzle diameter, up to 0.30 mm. Verify temperatures, speeds and firmware compatibility for your hardware and spool. These are starting points for calibration.
3. Adjust **Quick** settings or use **Advanced** and search. The reset arrow restores an individual preset value. Name and save your profile, update it, or save a copy. Profiles belong to your local OctoPrint account. You can also slice without saving a profile.
4. Choose an approved version and **Slice model**. The worker centers the STL and generates plain G-code locally. OctoPrint stores the file in **Files**. Check the result in **GCode Viewer** and verify the connected printer, nozzle, filament and clear bed before confirming **Start print**. For development, use **VIRTUAL**.

**Import** reads a single Cura `.curaprofile` archive or `.cfg`, PrusaSlicer `.ini`, or OrcaSlicer `.json` file up to 1 MB. Choose the hardware and filament first. Older imports need to be imported again to pick up new mappings.

Cura exports changes to a saved profile. Update the profile with your current changes in Cura before exporting. Open the import report to see the original values, controls they affect and skipped entries. Search by a Cura key such as `support_structure` to find its controls. The report stays with the saved profile.

For Cura 5.2 Creality Standard exports (setting version 20) with an Ender-3, 0.4 mm nozzle and Generic PLA, the importer also uses matching base values for common settings. Fields marked **Cura file** come from the archive, **Cura base** indicates inherited settings, and other fields start from the selected PrusaSlicer preset. Check supports and cooling when they are absent from the file. Tree supports translate to organic supports. Pattern, spacing, and cooling behavior can differ between engines. The importer does not execute expressions, machine scripts or post-processing commands.

**Limits.** The worker includes a selection of PrusaSlicer's single-extruder FFF presets with rectangular or circular beds. Use the STL download if your exact setup is missing. Slice jobs have a 150-second engine timeout and a 64 MB output limit. Slicing requires AI Print, Slice and File Upload permissions. Starting a print also requires file list, selection and print permissions.

## Tests

```sh
docker compose run --rm --build plugin-tests
docker compose run --rm --build worker-tests
```

The tests do not call OpenAI or need a key.

## Develop together

Create a branch for each change with `git switch -c your-feature`. Edit the plugin in `plugin/octoprint_ai/` in your own checkout, then run `docker compose restart octoprint` to reload it. After changing `worker/`, run `docker compose up -d --build`. The container reads the source directly from the checkout. After pulling your teammate's changes, run `docker compose up -d --build` and then `docker compose restart octoprint`.

Push your branch and open a pull request against `main`. Collaborators with write access can push branches directly. Contributors can also fork the repository and open a pull request from their fork.

Use `docker compose down` to stop the development instance and keep its local data.

[Official OctoPrint Docker image](https://github.com/OctoPrint/octoprint-docker) · [Virtual Printer documentation](https://docs.octoprint.org/en/main/bundledplugins/virtual_printer.html)
