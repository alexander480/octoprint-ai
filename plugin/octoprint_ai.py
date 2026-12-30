"""Starter plugin for the shared OctoPrint development environment."""

import octoprint.plugin


class OctoPrintAIPlugin(octoprint.plugin.StartupPlugin):
    def on_after_startup(self):
        self._logger.info("OctoPrint AI development plugin is running")


__plugin_name__ = "OctoPrint AI"
__plugin_pythoncompat__ = ">=3.10,<4"
__plugin_implementation__ = OctoPrintAIPlugin()
