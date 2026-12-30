"""The parts of the plugin class that protect the key and the prompt."""

import octoprint.plugin
import octoprint_ai
from octoprint_ai import OctoPrintAIPlugin


def test_key_is_never_returned_or_overwritten_by_the_settings_dialog(monkeypatch):
    plugin = OctoPrintAIPlugin()
    assert ["openai_api_key"] in plugin.get_settings_restricted_paths()["never"]

    seen = {}
    monkeypatch.setattr(
        octoprint.plugin.SettingsPlugin, "on_settings_save", lambda self, data: seen.update(data)
    )
    plugin.on_settings_save({"openai_api_key": None, "system_prompt": None, "material": "PETG"})
    assert seen == {"material": "PETG"}


def test_every_placeholder_in_the_shipped_prompt_is_filled():
    import os
    import re

    path = os.path.join(os.path.dirname(octoprint_ai.__file__), "prompts", "system_prompt.md")
    with open(path, encoding="utf-8") as f:
        names = set(re.findall(r"\{(\w+)\}", f.read()))
    assert names == {
        "bed_x", "bed_y", "bed_z", "bed_shape", "nozzle", "material", "overall", "structure", "fit", "details"
    }


def test_no_name_clashes_with_what_octoprint_injects():
    injected = {
        "_identifier", "_plugin_name", "_plugin_version", "_plugin_info", "_basefolder", "_logger",
        "_settings", "_plugin_manager", "_printer_profile_manager", "_event_bus", "_analysis_queue",
        "_slicing_manager", "_file_manager", "_printer", "_app_session_manager",
        "_plugin_lifecycle_manager", "_user_manager", "_connectivity_checker", "_data_folder",
    }
    assert not injected & {n for n in vars(OctoPrintAIPlugin) if not n.startswith("__")}
