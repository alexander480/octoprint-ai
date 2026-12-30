"""AI Print: describe a part, get a checked 3D model, change it, approve it."""

import functools
import os

import flask
import octoprint.plugin
from octoprint.access import ADMIN_GROUP
from octoprint.access.permissions import Permissions
from octoprint.server.util.flask import no_firstrun_access

from . import pipeline, scad
from .jobs import Busy, Jobs
from .openai_client import DEFAULT_BASE_URL, OpenAIClient, OpenAIError
from .store import NotFound, Store
from .usage import GenerationUsage
from .worker_client import BuildFailed, WorkerClient, WorkerUnavailable

MAX_PROMPT_CHARS = 4000
MAX_SYSTEM_PROMPT_CHARS = 30_000
MAX_AUDIO_BYTES = 10 * 1024 * 1024

route = octoprint.plugin.BlueprintPlugin.route


class UserError(Exception):
    """Something the user can fix. The message is shown as it is."""


def _api(permission):
    """Checks the permission and turns known errors into messages for the page."""

    def decorate(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            try:
                return flask.jsonify(view(*args, **kwargs))
            except NotFound as e:
                return flask.make_response(flask.jsonify(error=str(e)), 404)
            except Busy as e:
                return flask.make_response(flask.jsonify(error=str(e)), 409)
            except (UserError, ValueError) as e:
                return flask.make_response(flask.jsonify(error=str(e)), 400)
            except (OpenAIError, WorkerUnavailable, BuildFailed) as e:
                return flask.make_response(flask.jsonify(error=str(e)), 502)

        return no_firstrun_access(permission.require(403)(wrapped))

    return decorate


def _body():
    data = flask.request.get_json(silent=True)
    if not isinstance(data, dict):
        raise UserError("Expected a JSON object.")
    return data


def _text(data, name, limit, required=True):
    value = data.get(name)
    if value is None and not required:
        return ""
    if not isinstance(value, str) or (required and not value.strip()):
        raise UserError(f"Missing {name.replace('_', ' ')}.")
    if len(value) > limit:
        raise UserError(f"The {name.replace('_', ' ')} is too long (limit {limit} characters).")
    return value.strip()


class OctoPrintAIPlugin(
    octoprint.plugin.StartupPlugin,
    octoprint.plugin.SettingsPlugin,
    octoprint.plugin.TemplatePlugin,
    octoprint.plugin.AssetPlugin,
    octoprint.plugin.BlueprintPlugin,
):
    USE = Permissions.PLUGIN_OCTOPRINT_AI_USE
    ADMIN = Permissions.SETTINGS

    def initialize(self):
        self._store = Store(os.path.join(self.get_plugin_data_folder(), "projects"))
        self._jobs = Jobs(self._explain)
        self._worker = WorkerClient(os.environ.get("AI_WORKER_URL", "http://worker:8000"))
        prompt_file = os.path.join(os.path.dirname(__file__), "prompts", "system_prompt.md")
        with open(prompt_file, encoding="utf-8") as f:
            self._default_prompt = f.read().strip()

    def on_after_startup(self):
        self._logger.info("OctoPrint AI development plugin is running")

    # Settings and page

    def get_settings_defaults(self):
        return {
            "openai_api_key": "",
            "model": "gpt-6.3-astra",
            "material": "PLA",
            "system_prompt": "",
        }

    def get_settings_restricted_paths(self):
        return {"never": [["openai_api_key"]], "admin": [["system_prompt"]]}

    def on_settings_save(self, data):
        # These have their own endpoints. The settings dialog only ever sees an empty key,
        # so saving what it sends back would erase the real one.
        data.pop("openai_api_key", None)
        data.pop("system_prompt", None)
        return super().on_settings_save(data)

    def get_template_configs(self):
        return [
            {"type": "tab", "name": "AI Print", "custom_bindings": True},
            {"type": "settings", "name": "AI Print", "custom_bindings": True},
        ]

    def is_template_autoescaped(self):
        return True

    def get_assets(self):
        return {"js": ["js/octoprint_ai.js"], "css": ["css/octoprint_ai.css"]}

    def is_blueprint_csrf_protected(self):
        return True

    def is_blueprint_protected(self):
        return False  # every route checks its own permission

    def get_permissions(self, *args, **kwargs):
        return [
            {
                "key": "USE",
                "name": "Use AI Print",
                "description": "Allows designing parts, which spends OpenAI credit",
                "default_groups": [ADMIN_GROUP],
                "roles": ["use"],
            }
        ]

    def get_body_sizes(self, current, *args, **kwargs):
        return [("POST", r"/transcribe", MAX_AUDIO_BYTES)]

    # Helpers

    def _explain(self, error):
        if isinstance(error, (OpenAIError, WorkerUnavailable, BuildFailed, UserError, NotFound)):
            return str(error)
        self._logger.error("Making a part failed", exc_info=error)
        return "Something went wrong. The OctoPrint log has the details."

    def _openai(self):
        key = self._settings.get(["openai_api_key"])
        if not key:
            raise UserError("Save an OpenAI API key in the AI Print settings first.")
        return OpenAIClient(key, os.environ.get("OPENAI_BASE_URL", DEFAULT_BASE_URL))

    def _printer_limits(self):
        profile = self._printer_profile_manager.get_current_or_default()
        volume = profile["volume"]
        return {
            "name": profile.get("name", ""),
            "bed": {
                "x": float(volume["width"]),
                "y": float(volume["depth"]),
                "z": float(volume["height"]),
                "round": volume.get("formFactor") == "circular",
            },
            "nozzle": float(profile["extruder"]["nozzleDiameter"]),
        }

    def _system_prompt(self):
        return self._settings.get(["system_prompt"]) or self._default_prompt

    def _filled_prompt(self, printer):
        bed = printer["bed"]
        return pipeline.fill_prompt(
            self._system_prompt(),
            {
                "bed_x": f"{bed['x']:g}",
                "bed_y": f"{bed['y']:g}",
                "bed_z": f"{bed['z']:g}",
                "bed_shape": "round" if bed["round"] else "rectangular",
                "nozzle": f"{printer['nozzle']:g}",
                "material": self._settings.get(["material"]) or "PLA",
            },
        )

    @staticmethod
    def _with_parameters(version):
        scale = version.get("scale_percent", 100)
        source = scad.unscaled_code(version["code"], scale)
        return {**version, "scale_percent": scale, "parameters": scad.read_parameters(source)}

    # Setup

    @route("/status", methods=["GET"])
    @_api(USE)
    def status(self):
        return {
            "key_saved": bool(self._settings.get(["openai_api_key"])),
            "worker_up": self._worker.is_up(),
            "model": self._settings.get(["model"]),
            "material": self._settings.get(["material"]),
            "printer": self._printer_limits(),
        }

    @route("/key", methods=["POST"])
    @_api(ADMIN)
    def save_key(self):
        key = _text(_body(), "key", 500)
        if not key.isascii() or any(c.isspace() for c in key):
            raise UserError("That does not look like an API key.")
        self._settings.set(["openai_api_key"], key)
        self._settings.save(trigger_event=True)
        return {"key_saved": True}

    @route("/key", methods=["DELETE"])
    @_api(ADMIN)
    def delete_key(self):
        self._settings.set(["openai_api_key"], "")
        self._settings.save(trigger_event=True)
        return {"key_saved": False}

    @route("/models", methods=["GET"])
    @_api(USE)
    def models(self):
        return {"models": self._openai().list_models()}

    @route("/system_prompt", methods=["GET"])
    @_api(ADMIN)
    def read_system_prompt(self):
        return {"text": self._system_prompt(), "default": self._default_prompt}

    @route("/system_prompt", methods=["POST"])
    @_api(ADMIN)
    def save_system_prompt(self):
        text = _text(_body(), "text", MAX_SYSTEM_PROMPT_CHARS, required=False)
        # Storing nothing for the default lets later improvements in the repo take effect.
        self._settings.set(["system_prompt"], "" if text == self._default_prompt else text)
        self._settings.save(trigger_event=True)
        return {"text": self._system_prompt(), "default": self._default_prompt}

    # Making parts

    @route("/transcribe", methods=["POST"])
    @_api(USE)
    def transcribe(self):
        audio = flask.request.get_data()
        if not audio:
            raise UserError("The recording is empty.")
        return {"text": self._openai().transcribe(audio, flask.request.mimetype)}

    @route("/generate", methods=["POST"])
    @_api(USE)
    def generate(self):
        data = _body()
        prompt = _text(data, "prompt", MAX_PROMPT_CHARS)
        model = _text(data, "model", 100)
        clarifications = data.get("clarifications") or []
        if not isinstance(clarifications, list) or len(clarifications) > 10:
            raise UserError("Too many answers. Start again with a fuller description.")
        clarifications = [
            {
                "question": _text(item if isinstance(item, dict) else {}, "question", 1000),
                "answer": _text(item if isinstance(item, dict) else {}, "answer", MAX_PROMPT_CHARS),
            }
            for item in clarifications
        ]

        project_id = data.get("project")
        base = self._store.version(project_id, int(data["version"])) if project_id else None
        scale = base.get("scale_percent", 100) if base else 100
        allow_assembly = data.get("allow_assembly") is True
        source = scad.unscaled_code(base["code"], scale) if base else None
        client = self._openai()
        printer = self._printer_limits()
        instructions = self._filled_prompt(printer)
        instructions += (
            "\nDescribe the final design in summary for every answer and repair. "
            "List required hardware, adhesives, and assembly steps in assembly_requirements. "
            "Prefer a single part or print-in-place mechanism."
        )
        instructions += (
            "\nThe user permits assembly for this request."
            if allow_assembly
            else "\nAssembly is disabled. Ask before requiring hardware, glue, or assembly."
        )
        if scale != 100:
            instructions += (
                f"\nThe app uniformly scales your source to {scale:g}% after generation. "
                "Account for that scale when the user specifies final dimensions. "
                "Report expected_size_mm before scaling."
            )
        message = pipeline.first_message(prompt, clarifications, source)
        usage = GenerationUsage()

        def build(code, size, parts):
            return self._worker.build(
                scad.scaled_code(code, scale), printer["bed"],
                [dimension * scale / 100 for dimension in size], parts,
            )

        def work(progress, begin_save):
            result = pipeline.generate(
                ask=lambda messages: client.design(model, instructions, messages, usage.record),
                build=build,
                message=message,
                progress=progress,
                allow_assembly=allow_assembly,
            )
            if "question" in result:
                return result
            design = result["design"]
            begin_save()
            saved, number = self._store.add_version(
                stl=result["stl"],
                code=scad.scaled_code(design["code"], scale),
                report=result["report"],
                prompt=prompt,
                details={
                    "title": design["title"],
                    "summary": design["summary"],
                    "assumptions": design["assumptions"],
                    "assembly_requirements": design["assembly_requirements"],
                    "usage": usage.summary(),
                    "scale_percent": scale,
                    "part_count": design["part_count"],
                    "model": model,
                    "attempts": result["attempts"],
                    "source": "edit" if base else "prompt",
                    "based_on": base["number"] if base else None,
                },
                project_id=project_id,
            )
            return {"project": saved, "version": number}

        return {"job": self._jobs.start(work, usage.summary)}

    @route("/projects/<project_id>/versions/<int:number>/parameters", methods=["POST"])
    @_api(USE)
    def change_sizes(self, project_id, number):
        data = _body()
        values = data.get("values", {})
        if not isinstance(values, dict):
            raise UserError("Sizes must be a JSON object.")
        base = self._store.version(project_id, number)
        old_scale = base.get("scale_percent", 100)
        scale = scad.scale_percent(data.get("scale_percent", old_scale))
        if not values and scale == old_scale:
            raise UserError("Change a size or the overall scale before rebuilding.")
        source = scad.unscaled_code(base["code"], old_scale)
        if values:
            source = scad.change_parameters(source, values)
        code = scad.scaled_code(source, scale)
        printer = self._printer_limits()

        def work(progress, begin_save):
            progress("Rebuilding with the new sizes")
            stl, report = self._worker.build(code, printer["bed"], None, base["part_count"])
            changes = [f"{name} = {float(value):g}" for name, value in values.items()]
            if scale != old_scale:
                changes.append(f"overall scale = {scale:g}%")
            begin_save()
            _, new_number = self._store.add_version(
                stl=stl,
                code=code,
                report=report,
                prompt="Changed sizes: " + ", ".join(changes),
                details={
                    key: base[key]
                    for key in ("title", "assumptions", "part_count", "model")
                }
                | {
                    "summary": "Dimensions adjusted locally. The preview shows the rebuilt part’s measurements.",
                    "assembly_requirements": base.get("assembly_requirements"),
                    "scale_percent": scale,
                    "attempts": 1,
                    "source": "sizes",
                    "based_on": number,
                },
                project_id=project_id,
            )
            return {"project": project_id, "version": new_number}

        return {"job": self._jobs.start(work)}

    @route("/jobs/<job_id>", methods=["GET"])
    @_api(USE)
    def job(self, job_id):
        job = self._jobs.get(job_id)
        if not job:
            raise NotFound("That task is no longer known. OctoPrint may have restarted.")
        return job

    @route("/jobs/<job_id>/cancel", methods=["POST"])
    @_api(USE)
    def cancel_job(self, job_id):
        self._jobs.cancel(job_id)
        return {}

    # Saved parts

    @route("/projects", methods=["GET"])
    @_api(USE)
    def projects(self):
        return {"projects": self._store.projects()}

    @route("/projects/<project_id>", methods=["GET"])
    @_api(USE)
    def project(self, project_id):
        project = self._store.project(project_id)
        project["versions"] = [self._with_parameters(v) for v in project["versions"]]
        return project

    @route("/projects/<project_id>", methods=["DELETE"])
    @_api(USE)
    def delete_project(self, project_id):
        self._store.delete(project_id)
        return {}

    @route("/projects/<project_id>/versions/<int:number>/approve", methods=["POST"])
    @_api(USE)
    def approve(self, project_id, number):
        self._store.approve(project_id, number)
        return {}

    @route("/projects/<project_id>/versions/<int:number>/<name>", methods=["GET"])
    @no_firstrun_access
    @USE.require(403)
    def download(self, project_id, number, name):
        try:
            data = self._store.file(project_id, number, name)
        except NotFound:
            flask.abort(404)
        response = flask.make_response(data)
        response.headers["Content-Type"] = (
            "model/stl" if name.endswith(".stl") else "text/plain; charset=utf-8"
        )
        response.headers["Content-Disposition"] = f'attachment; filename="v{number}-{name}"'
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "private, max-age=3600"
        return response


__plugin_name__ = "OctoPrint AI"
__plugin_pythoncompat__ = ">=3.10,<4"
__plugin_implementation__ = OctoPrintAIPlugin()
__plugin_hooks__ = {
    "octoprint.access.permissions": __plugin_implementation__.get_permissions,
    "octoprint.server.http.bodysize": __plugin_implementation__.get_body_sizes,
}
