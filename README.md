# OctoPrint AI development

Both developers can run the same pinned OctoPrint image on their own computer. Each checkout has its own local OctoPrint account, settings, and uploads in a Docker volume.

## First run

1. Start Docker Desktop or Docker Engine with Docker Compose v2 or newer.
2. From your copy of this project, run `docker compose up -d`.
3. Open [OctoPrint](http://127.0.0.1:8088), finish the setup wizard, and create your own local admin account.
4. Open **Settings → Virtual Printer**, enable it, and save. In the Connection panel select **VIRTUAL** as the serial port and click **Connect**. Refresh the page if the port list does not update.
5. Run `docker compose logs octoprint` and look for **OctoPrint AI development plugin is running**.

If port 8088 is busy, add `OCTOPRINT_PORT=8089` to a local `.env` file, rerun `docker compose up -d`, and use port 8089.

## Develop together

Share this project through a common Git repository and work on separate branches. Edit `plugin/octoprint_ai.py` in your own checkout, then run `docker compose restart octoprint` to reload it. The container reads the source directly from the checkout. After pulling your teammate's changes, restart the same way.

Use `docker compose down` to stop the development instance and keep its local data.

[Official OctoPrint Docker image](https://github.com/OctoPrint/octoprint-docker) · [Virtual Printer documentation](https://docs.octoprint.org/en/main/bundledplugins/virtual_printer.html)
