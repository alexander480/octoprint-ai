$(function () {
    var URL = "plugin/octoprint_ai/";
    var MAX_RECORDING_MS = 2 * 60 * 1000;

    function errorText(xhr) {
        var body = xhr && xhr.responseJSON;
        if (body && body.error) return body.error;
        if (xhr && xhr.status === 403) return "You are not allowed to do that. Log in and try again.";
        return "OctoPrint did not answer. Check that it is running and try again.";
    }

    function usageText(usage) {
        if (!usage) return "Usage unavailable";
        if (!usage.responses) return "";
        var tokens = (usage.input_tokens + usage.output_tokens).toLocaleString();
        if (!usage.complete) return tokens + " reported tokens · total cost unavailable";
        if (usage.estimated_usd === null) return tokens + " tokens · cost unavailable";
        var dollars = usage.estimated_usd;
        var estimate = dollars > 0 && dollars < 0.000001 ? "<$0.000001" : "$" + dollars.toFixed(dollars < 0.01 ? 6 : 4);
        return "Estimated " + estimate + " USD · " + tokens + " tokens";
    }

    function numericControl(p) {
        var value = ko.observable(p.value);
        var span = Math.max(Math.ceil(Math.abs(p.value) / 2), 1);
        var configured = Number.isFinite(p.min) && Number.isFinite(p.max) && p.min < p.max;
        var min = Math.min(p.value, configured ? p.min : p.value - span);
        var max = Math.max(p.value, configured ? p.max : p.value + span);
        function valid() {
            var number = Number(value());
            return String(value()).trim() !== "" && Number.isFinite(number)
                && (p.isScale ? number >= 1 && number <= 1000 : Math.abs(number) <= 100000);
        }
        return Object.assign({}, p, {
            value: value,
            isChanged: ko.pureComputed(function () { return valid() && Number(value()) !== p.value; }),
            isValid: ko.pureComputed(valid),
            slider: ko.pureComputed({
                read: function () { return valid() ? Math.min(max, Math.max(min, Number(value()))) : p.value; },
                write: function (next) { value(next); }
            }),
            min: min,
            max: max,
            step: p.isScale ? 1 : p.step
        });
    }

    function AIPrintViewModel(parameters) {
        var self = this;
        self.loginState = parameters[0];
        self.access = parameters[1];
        self.settingsViewModel = parameters[2];

        // Setup
        self.keySaved = ko.observable(false);
        self.workerUp = ko.observable(true);
        self.printer = ko.observable(null);
        self.statusLoaded = ko.observable(false);
        self.models = ko.observableArray([]);
        self.modelChoice = ko.observable("");
        self.customModel = ko.observable("");
        self.modelsError = ko.observable("");
        self.OTHER = "Other model...";
        self.modelOptions = ko.pureComputed(function () {
            return self.models().concat([self.OTHER]);
        });
        self.model = ko.pureComputed(function () {
            return self.modelChoice() === self.OTHER ? self.customModel().trim() : self.modelChoice();
        });
        self.allowed = ko.pureComputed(function () {
            return self.loginState.hasPermission(self.access.permissions.PLUGIN_OCTOPRINT_AI_USE);
        });

        // The part on screen
        self.prompt = ko.observable("");
        self.change = ko.observable("");
        self.question = ko.observable("");
        self.questionParts = ko.observableArray([]);
        self.allowAssembly = ko.observable(false);
        self.lastUsage = ko.observable("");
        self.answer = ko.observable("");
        self.project = ko.observable(null);
        self.version = ko.observable(null);
        self.sizes = ko.observableArray([]);
        self.scale = ko.observable(numericControl({isScale: true, value: 100, min: 1, max: 1000}));
        self.sizeGroups = ko.pureComputed(function () {
            return [
                ["overall", "Overall dimensions"],
                ["structure", "Walls and supports"],
                ["fit", "Holes and clearances"],
                ["details", "Other details"]
            ].map(function (group) {
                return {title: group[1], fields: self.sizes().filter(function (size) { return size.group === group[0]; })};
            }).filter(function (group) { return group.fields.length; });
        });
        self.recent = ko.observableArray([]);
        self.viewerError = ko.observable("");
        self.error = ko.observable("");
        self.examples = [
            "A phone stand, 80 mm wide, tilted back 20 degrees",
            "A coat hook that hangs over a 40 mm thick door",
            "A 60 x 40 x 25 mm box with a lid that slides on"
        ];

        // Work in progress
        self.jobId = ko.observable(null);
        self.jobState = ko.observable(null);
        self.progress = ko.observable("");
        self.seconds = ko.observable(0);
        self.recordingFor = ko.observable(null);
        self.transcribing = ko.observable(null);
        self.busy = ko.pureComputed(function () {
            return self.jobId() !== null;
        });

        self.ready = ko.pureComputed(function () {
            return self.keySaved() && self.workerUp() && !self.busy() && !!self.model();
        });
        self.canGenerate = ko.pureComputed(function () {
            return self.ready() && !!self.prompt().trim();
        });
        self.canChange = ko.pureComputed(function () {
            return self.ready() && !!self.change().trim() && !!self.version();
        });
        /** Ticking the box under a question is an answer by itself. */
        self.justAllowed = ko.pureComputed(function () {
            return !!self.question() && self.allowAssembly() && !self.request.allow_assembly;
        });
        self.canAnswer = ko.pureComputed(function () {
            return self.ready() && (!!self.answer().trim() || self.justAllowed());
        });
        self.sizesChanged = ko.pureComputed(function () {
            return self.sizes().some(function (s) {
                return s.isChanged();
            });
        });
        self.sizesValid = ko.pureComputed(function () {
            return self.sizes().every(function (s) {
                return s.isValid();
            });
        });
        self.canRebuild = ko.pureComputed(function () {
            return self.workerUp() && !self.busy() && self.sizesValid() && self.scale().isValid()
                && (self.sizesChanged() || self.scale().isChanged());
        });
        self.versionCost = ko.pureComputed(function () {
            var version = self.version();
            if (!version) return "";
            return version.source === "sizes" ? "$0 USD · local rebuild" : usageText(version.usage);
        });
        self.passed = ko.pureComputed(function () {
            return !!self.version() && self.version().report.passed;
        });
        self.approved = ko.pureComputed(function () {
            return !!self.version() && !!self.version().approved;
        });
        self.sizeText = ko.pureComputed(function () {
            if (!self.version()) return "";
            return self
                .version()
                .report.size_mm.map(function (v) {
                    return Number(v.toFixed(1));
                })
                .join(" x ");
        });
        self.stlUrl = ko.pureComputed(function () {
            return self.version() ? self.fileUrl(self.version(), "model.stl") : "#";
        });
        self.scadUrl = ko.pureComputed(function () {
            return self.version() ? self.fileUrl(self.version(), "model.scad") : "#";
        });

        self.fileUrl = function (version, name) {
            return (
                OctoPrint.getBaseUrl() + URL + "projects/" + self.project().id +
                "/versions/" + version.number + "/" + name
            );
        };

        function send(method, path, data) {
            return OctoPrint.ajax(method, URL + path, {
                data: data === undefined ? undefined : JSON.stringify(data),
                contentType: "application/json; charset=UTF-8"
            });
        }

        function showError(xhr) {
            self.error(errorText(xhr));
        }

        // Setup

        self.refresh = function () {
            if (!self.allowed()) return;
            send("GET", "status").done(function (status) {
                self.keySaved(status.key_saved);
                self.workerUp(status.worker_up);
                self.printer(status.printer);
                self.statusLoaded(true);
                if (!self.model()) self.chooseModel(localStorage["aip.model"] || status.model);
                if (self.viewer && !self.version()) {
                    self.viewer.setBed(status.printer.bed);
                    self.viewer.resetView();
                }
                if (status.key_saved && !self.models().length) self.loadModels();
            });
            self.loadRecent();
        };

        self.chooseModel = function (name) {
            if (!name) return;
            if (self.models().indexOf(name) === -1) self.models.unshift(name);
            self.modelChoice(name);
        };

        self.loadModels = function () {
            self.modelsError("");
            send("GET", "models")
                .done(function (reply) {
                    var current = self.model();
                    var wasOther = self.modelChoice() === self.OTHER;
                    self.models(reply.models);
                    if (wasOther) self.modelChoice(self.OTHER);
                    else self.chooseModel(current);
                })
                .fail(function (xhr) {
                    self.modelsError(errorText(xhr));
                });
        };

        self.model.subscribe(function (name) {
            if (name) localStorage["aip.model"] = name;
        });

        self.openSettings = function () {
            self.settingsViewModel.show("settings_plugin_octoprint_ai");
        };

        // Making parts

        self.useExample = function (text) {
            self.prompt(text);
        };

        self.generate = function () {
            if (!self.canGenerate()) return;
            self.request = {prompt: self.prompt().trim(), model: self.model(), clarifications: []};
            self.startGenerate();
        };

        self.requestChange = function () {
            if (!self.canChange()) return;
            self.request = {
                prompt: self.change().trim(),
                model: self.model(),
                clarifications: [],
                project: self.project().id,
                version: self.version().number
            };
            self.startGenerate();
        };

        self.sendAnswer = function () {
            if (!self.canAnswer()) return;
            self.request.clarifications.push({
                question: self.question(),
                answer: self.answer().trim() || "Extra parts and assembly are allowed."
            });
            self.request.model = self.model();
            self.startGenerate();
        };

        self.dropQuestion = function () {
            self.question("");
            self.answer("");
            self.questionParts([]);
        };

        self.startGenerate = function () {
            var isEdit = !!self.request.project;
            self.request.allow_assembly = self.allowAssembly();
            self.follow(send("POST", "generate", self.request), function () {
                if (isEdit) self.change("");
                else self.prompt("");
            });
        };

        self.rebuild = function () {
            if (!self.canRebuild()) return;
            var values = {};
            self.sizes().forEach(function (s) {
                if (s.isChanged()) values[s.name] = Number(s.value());
            });
            self.follow(
                send(
                    "POST",
                    "projects/" + self.project().id + "/versions/" + self.version().number + "/parameters",
                    {values: values, scale_percent: Number(self.scale().value())}
                )
            );
        };

        /** Waits for a background task and opens the version it made. */
        self.follow = function (started, onSaved) {
            self.error("");
            self.lastUsage("");
            self.progress("Starting");
            self.seconds(0);
            self.jobId("starting");
            self.jobState(null);
            var begin = Date.now();
            var clock = setInterval(function () {
                self.seconds(Math.round((Date.now() - begin) / 1000));
            }, 1000);
            function finish() {
                clearInterval(clock);
                self.jobId(null);
                self.jobState(null);
            }

            started.fail(function (xhr) {
                finish();
                showError(xhr);
            });
            started.done(function (reply) {
                var misses = 0;
                self.jobId(reply.job);
                (function poll() {
                    send("GET", "jobs/" + reply.job)
                        .done(function (job) {
                            misses = 0;
                            self.jobState(job.state);
                            if (["running", "cancelling", "saving"].includes(job.state)) {
                                self.progress(job.progress);
                                setTimeout(poll, 1000);
                                return;
                            }
                            finish();
                            if (job.state === "failed") self.error(job.error);
                            if (job.usage && (job.state !== "done" || job.result.question)) {
                                self.lastUsage(usageText(job.usage));
                            }
                            if (job.state !== "done") return;
                            if (job.result.question) {
                                self.answer("");
                                self.question(job.result.question);
                                self.questionParts(job.result.assembly_requirements || []);
                                return;
                            }
                            self.dropQuestion();
                            if (onSaved) onSaved();
                            self.openProject(job.result.project, job.result.version);
                            self.loadRecent();
                        })
                        .fail(function (xhr) {
                            misses += 1;
                            if (xhr.status !== 404 && xhr.status !== 403 && misses < 5) {
                                setTimeout(poll, 2000);
                                return;
                            }
                            finish();
                            showError(xhr);
                        });
                })();
            });
        };

        self.cancel = function () {
            if (self.jobState() === "running") {
                send("POST", "jobs/" + self.jobId() + "/cancel", {}).fail(showError);
            }
        };

        // Saved parts

        self.loadRecent = function () {
            send("GET", "projects").done(function (reply) {
                self.recent(reply.projects);
            });
        };

        self.openRecent = function (item) {
            self.error("");
            self.dropQuestion();
            self.openProject(item.id);
        };

        self.openProject = function (id, number) {
            send("GET", "projects/" + id)
                .done(function (project) {
                    var sameProject = self.project() && self.project().id === id;
                    self.project(project);
                    var versions = project.versions;
                    var wanted = versions.filter(function (v) {
                        return v.number === number;
                    })[0];
                    self.showVersion(wanted || versions[versions.length - 1], sameProject);
                })
                .fail(showError);
        };

        self.showVersion = function (version, keepView) {
            if (!version) return;
            self.version(version);
            // Edits start with what was allowed for this version. A drafted change or an open
            // question keeps its own choice. Versions from before this setting allow everything,
            // because nothing says what they need.
            if (!self.question() && !self.change().trim()) {
                self.allowAssembly(
                    typeof version.allow_assembly === "boolean"
                        ? version.allow_assembly
                        : !Array.isArray(version.assembly_requirements)
                            || version.assembly_requirements.length > 0
                );
            }
            self.sizes(version.parameters.map(numericControl));
            self.scale(numericControl({isScale: true, value: version.scale_percent, min: 1, max: 1000}));
            self.showModel(version, keepView === true);
        };

        self.showModel = function (version, keepView) {
            fetch(self.fileUrl(version, "model.stl"), {credentials: "same-origin"})
                .then(function (response) {
                    if (!response.ok) throw new Error("status " + response.status);
                    return response.arrayBuffer();
                })
                .then(function (data) {
                    return self.viewerReady.then(function (viewer) {
                        if (viewer && self.version() === version) {
                            viewer.show(data, self.printer().bed, keepView);
                        }
                    });
                })
                .catch(function (e) {
                    log.error("AI Print: could not show the model", e);
                    self.error("The 3D model could not be loaded.");
                });
        };

        self.newPart = function () {
            self.version(null); // first, because the version panel reads the project
            self.project(null);
            self.sizes([]);
            self.change("");
            self.error("");
            self.lastUsage("");
            self.allowAssembly(false);
            self.dropQuestion();
            if (self.viewer) {
                self.viewer.clearPart();
                self.viewer.resetView();
            }
        };

        self.deleteProject = function () {
            var project = self.project();
            showConfirmationDialog({
                title: "Delete " + project.title + "?",
                message: "This deletes every version of this part. It cannot be undone.",
                proceed: "Delete",
                onproceed: function () {
                    send("DELETE", "projects/" + project.id)
                        .done(function () {
                            self.newPart();
                            self.loadRecent();
                        })
                        .fail(showError);
                }
            });
        };

        self.sendToSlicer = function () {
            $(document).trigger("aip:slice", self.approved() ? [self.project().id, self.version().number] : []);
        };

        self.approve = function () {
            var number = self.version().number;
            var id = self.project().id;
            send("POST", "projects/" + id + "/versions/" + number + "/approve", {})
                .done(function () {
                    self.openProject(id, number);
                })
                .fail(showError);
        };

        self.resetView = function () {
            if (self.viewer) self.viewer.resetView();
        };

        // Voice

        self.voiceAvailable = !!(
            window.isSecureContext &&
            navigator.mediaDevices &&
            window.MediaRecorder
        );
        self.voiceTitle = self.voiceAvailable
            ? "Speak instead of typing"
            : "Voice works only at localhost or over HTTPS";

        self.toggleVoice = function (field) {
            if (self.recordingFor()) {
                self.recorder.stop();
                return;
            }
            if (self.transcribing() || !self.voiceAvailable) return;
            self.error("");
            navigator.mediaDevices
                .getUserMedia({audio: true})
                .then(function (stream) {
                    var type = ["audio/webm", "audio/mp4", "audio/ogg"].filter(function (t) {
                        return MediaRecorder.isTypeSupported(t);
                    })[0];
                    var chunks = [];
                    self.recorder = new MediaRecorder(stream, type ? {mimeType: type} : {});
                    var limit = setTimeout(function () {
                        self.recorder.stop();
                    }, MAX_RECORDING_MS);
                    self.recorder.ondataavailable = function (e) {
                        chunks.push(e.data);
                    };
                    self.recorder.onstop = function () {
                        clearTimeout(limit);
                        stream.getTracks().forEach(function (track) {
                            track.stop();
                        });
                        self.recordingFor(null);
                        var mime = (self.recorder.mimeType || type || "").split(";")[0];
                        self.transcribe(field, new Blob(chunks, {type: mime}), mime);
                    };
                    self.recorder.start();
                    self.recordingFor(field);
                })
                .catch(function () {
                    self.error("The microphone could not be used. Allow it in the browser and try again.");
                });
        };

        self.transcribe = function (field, audio, mime) {
            self.transcribing(field);
            OctoPrint.ajax("POST", URL + "transcribe", {
                data: audio,
                contentType: mime,
                processData: false
            })
                .done(function (reply) {
                    var target = self[field];
                    if (!reply.text) self.error("No speech was heard. Try again closer to the microphone.");
                    else target((target().trim() + " " + reply.text).trim());
                })
                .fail(showError)
                .always(function () {
                    self.transcribing(null);
                });
        };

        self.voiceLabel = function (field) {
            if (self.recordingFor() === field) return "Stop";
            if (self.transcribing() === field) return "Writing...";
            return "Speak";
        };

        // Settings dialog

        self.newKey = ko.observable("");
        self.keyMessage = ko.observable("");
        self.promptText = ko.observable("");
        self.defaultPrompt = ko.observable("");
        self.promptMessage = ko.observable("");
        self.missingNames = ko.pureComputed(function () {
            if (!self.promptText()) return "";
            return ["{assembly_allowed}", "{scale_percent}"].filter(function (name) {
                return !self.promptText().includes(name);
            }).join(" and ");
        });

        self.saveKey = function () {
            self.keyMessage("");
            send("POST", "key", {key: self.newKey().trim()})
                .done(function () {
                    self.newKey("");
                    self.keySaved(true);
                    self.keyMessage("Key saved.");
                    self.loadModels();
                })
                .fail(function (xhr) {
                    self.keyMessage(errorText(xhr));
                });
        };

        self.removeKey = function () {
            send("DELETE", "key")
                .done(function () {
                    self.keySaved(false);
                    self.keyMessage("Key removed.");
                })
                .fail(function (xhr) {
                    self.keyMessage(errorText(xhr));
                });
        };

        self.savePrompt = function (text) {
            send("POST", "system_prompt", {text: text})
                .done(function (reply) {
                    self.promptText(reply.text);
                    self.promptMessage("Instructions saved. The next part uses them.");
                })
                .fail(function (xhr) {
                    self.promptMessage(errorText(xhr));
                });
        };
        self.saveEditedPrompt = function () {
            self.savePrompt(self.promptText());
        };
        self.restorePrompt = function () {
            self.savePrompt("");
        };

        self.onSettingsShown = function () {
            self.keyMessage("");
            self.promptMessage("");
            send("GET", "system_prompt").done(function (reply) {
                self.promptText(reply.text);
                self.defaultPrompt(reply.default);
            });
        };
        self.onSettingsHidden = function () {
            self.newKey("");
            self.refresh();
        };

        // OctoPrint hooks

        self.onBeforeBinding = function () {
            self.pluginSettings = self.settingsViewModel.settings.plugins.octoprint_ai;
        };

        self.onAfterBinding = function () {
            self.viewerReady = import(OctoPrint.getBaseUrl() + URL + "static/js/viewer.js")
                .then(function (module) {
                    self.viewer = new module.PartViewer(document.getElementById("aip_viewer"));
                    if (self.printer()) {
                        self.viewer.setBed(self.printer().bed);
                        self.viewer.resetView();
                    }
                    return self.viewer;
                })
                .catch(function (e) {
                    log.error("AI Print: the 3D view could not start", e);
                    self.viewerError(
                        "The 3D view could not start. Turn on hardware acceleration in your browser, or download the STL to look at it."
                    );
                    return null;
                });
        };

        self.onUserPermissionsChanged = self.onUserLoggedIn = self.onUserLoggedOut = function () {
            if (self.allowed()) self.refresh();
        };
        self.onTabChange = function (next) {
            if (next === "#tab_plugin_octoprint_ai") self.refresh();
        };
    }

    OCTOPRINT_VIEWMODELS.push({
        construct: AIPrintViewModel,
        dependencies: ["loginStateViewModel", "accessViewModel", "settingsViewModel"],
        elements: ["#tab_plugin_octoprint_ai", "#settings_plugin_octoprint_ai"]
    });
});
