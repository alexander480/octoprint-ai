$(function () {
    const base = "plugin/octoprint_ai/slicer";

    function request(path, data) {
        return OctoPrint.ajax(data ? "POST" : "GET", base + path, {
            data: data ? JSON.stringify(data) : undefined,
            contentType: "application/json"
        });
    }

    function recommendedQuality(names, nozzle) {
        const target = Math.min(0.3, Number(nozzle) / 2);
        function score(name) {
            const height = parseFloat(name);
            const distance = Number.isFinite(height) ? Math.abs(height - target) : 1;
            const specialty = /vase|spiral|ultra.?fast/i.test(name) ? 2 : 0;
            return specialty + distance + (/normal|quality|standard|balanced/i.test(name) ? 0 : 0.01);
        }
        return names.slice().sort((a, b) => score(a) - score(b))[0];
    }

    function SlicerViewModel([login, access, printer, files]) {
        const self = this;
        const has = key => login.hasPermission(access.permissions[key]);
        self.allowed = ko.pureComputed(() => has("PLUGIN_OCTOPRINT_AI_USE") && has("SLICE"));
        self.profiles = ko.observableArray([]);
        self.profile = ko.observable();
        self.name = ko.observable("");
        self.models = ko.observableArray([]);
        self.model = ko.observable();
        self.catalog = ko.observable({});
        self.machine = ko.observable();
        self.printer = ko.observable();
        self.material = ko.observable();
        self.quality = ko.observable();
        self.choices = ko.observable({});
        self.fields = ko.observableArray([]);
        self.search = ko.observable("");
        self.advanced = ko.observable(false);
        self.loading = ko.observable("");
        self.error = ko.observable("");
        self.notice = ko.observable("");
        self.skipped = ko.observable("");
        self.cura = ko.observableArray([]);
        self.curaSummary = ko.pureComputed(() => {
            const rows = self.cura();
            const file = rows.filter(row => !row.inherited);
            const inherited = rows.length - file.length;
            const missing = [];
            if (!file.some(row => row.key === "support_enable")) missing.push("support enable");
            if (!file.some(row => row.key === "support_structure")) missing.push("support style");
            if (!file.some(row => /^cool_fan_(enabled|speed(_min|_max)?)$/.test(row.key))) missing.push("fan speed");
            return {
                title: file.length + " Cura settings in file · " + inherited + " inherited · " +
                    file.filter(row => !row.targets.length).length + " skipped",
                missing: missing.length ? "Missing from this export — " + missing.join(", ") +
                    ". Check the values below before slicing." : "",
                base: inherited ? "Includes Cura 5.2 Ender-3 Standard defaults for 0.4 mm Generic PLA." : ""
            };
        });
        self.curaTargets = row => row.targets.map(key => specs.find(f => f.key === key)?.label || key).join(", ");
        self.result = ko.observable(null);
        self.busy = ko.pureComputed(() => !!self.loading());
        self.machines = ko.pureComputed(() =>
            Array.from(new Set(Object.values(self.catalog()).map(p => p.model))).sort()
        );
        self.variants = ko.pureComputed(() =>
            Object.keys(self.catalog()).filter(id => self.catalog()[id].model === self.machine())
        );
        self.variantName = id => {
            if (!id) return "";
            const p = self.catalog()[id];
            const duplicate = self.variants().some(other => other !== id && self.catalog()[other].nozzle === p.nozzle);
            return p.nozzle + " mm" + (duplicate ? " · " + id : "");
        };
        self.bed = ko.pureComputed(() => {
            const choice = self.catalog()[self.printer()];
            if (!choice) return "";
            const bed = choice.bed;
            return [bed.width, bed.height, bed.max_print_height].join(" × ") + " mm · " + bed.type;
        });
        self.materials = ko.pureComputed(() => {
            const names = Array.from(new Set(Object.values(self.choices()).flat()));
            return names.sort((a, b) => Number(/^Generic /i.test(b)) - Number(/^Generic /i.test(a)) || a.localeCompare(b));
        });
        self.qualities = ko.pureComputed(() =>
            Object.keys(self.choices()).filter(q => self.choices()[q].includes(self.material()))
        );
        self.recommended = ko.pureComputed(() => recommendedQuality(
            self.qualities(), self.catalog()[self.printer()]?.nozzle
        ));
        self.qualityName = name => {
            if (!name) return "";
            const short = full => full.split(" @")[0].replace(/ \([\d.]+ mm nozzle\)/i, "");
            const label = short(name);
            const unique = self.qualities().filter(other => short(other) === label).length === 1;
            return (unique ? label : name) + (name === self.recommended() ? " · Recommended" : "");
        };
        self.groups = ko.pureComputed(() => {
            const groups = new Map();
            const query = self.search().trim().toLowerCase();
            for (const field of self.fields()) {
                const text = [field.group, field.label, field.key, field.origin()].join(" ").toLowerCase();
                if (query ? !text.includes(query) : !self.advanced() && !field.quick) continue;
                const group = self.advanced() || query ? field.group : "Frequently used";
                if (!groups.has(group)) groups.set(group, []);
                groups.get(group).push(field);
            }
            return Array.from(groups, ([name, items]) => ({name, items}));
        });
        self.canPrint = ko.pureComputed(() => !self.busy() && printer.isReady() && printer.isOperational()
            && !printer.isPrinting() && !printer.isPaused() && has("FILES_LIST") && has("FILES_SELECT") && has("PRINT"));
        self.canSlice = ko.pureComputed(() => !self.busy() && self.fields().length > 0
            && !!self.model() && has("FILES_UPLOAD"));
        self.canUpload = ko.pureComputed(() => has("FILES_UPLOAD"));

        let specs = [];
        let pendingModel;
        function invalidate() {
            self.result(null);
            self.notice("");
            self.error("");
        }
        function fail(error) {
            self.error(error.responseJSON?.error || error.message || "OctoPrint could not complete this action.");
        }
        async function run(label, action) {
            if (self.busy()) return;
            self.error("");
            self.loading(label);
            try {
                await action();
            } catch (error) {
                fail(error);
            } finally {
                self.loading("");
            }
        }
        function chooseModel() {
            const id = pendingModel || self.model();
            self.model(self.models().some(m => m.id === id) ? id : undefined);
            pendingModel = null;
        }
        function refresh() {
            if (!self.allowed()) return;
            run("Loading printer presets…", async () => {
                const data = await request("");
                specs = data.fields;
                self.catalog(data.printers);
                self.profiles(data.profiles);
                self.models(data.models.map(m => ({...m, id: m.project + "/" + m.number,
                    label: m.title + " · v" + m.number})));
                chooseModel();
            });
        }
        function selection() {
            return {printer: self.printer(), quality: self.quality(), filament: self.material()};
        }
        function overrides() {
            const result = {};
            for (const field of self.fields()) {
                if (field.changed()) result[field.key] = field.value();
            }
            return result;
        }
        function clearFields() {
            invalidate();
            self.skipped("");
            self.cura([]);
            self.fields([]);
        }
        async function loadFields(changes = {}) {
            clearFields();
            if (!self.quality()) return;
            const {settings} = await request("/defaults", selection());
            self.fields(specs.filter(f => f.key in settings).map(spec => {
                const original = settings[spec.key];
                const value = ko.observable(changes[spec.key] ?? original);
                value.subscribe(invalidate);
                const options = spec.options ? Array.from(new Set([...spec.options, original])) : null;
                const toggle = !options && spec.min === null;
                const origin = ko.pureComputed(() => {
                    const source = self.cura().find(row => row.targets.includes(spec.key));
                    if (!source) return "";
                    return (source.inherited ? "Cura base" : "Cura file") + " · " + source.key;
                });
                return {...spec, options, toggle, value, original, origin,
                    changed: ko.pureComputed(() => value() !== original),
                    checked: ko.pureComputed({read: () => value() === "1", write: yes => value(yes ? "1" : "0")})};
            }));
        }
        self.machineChanged = function () {
            clearFields();
            self.printer(undefined);
            self.choices({});
            self.material(undefined);
            self.quality(undefined);
        };
        self.printerChanged = function () {
            clearFields();
            self.material(undefined);
            self.quality(undefined);
            self.choices({});
            if (self.printer()) run("Finding compatible filaments…", async () => {
                self.choices(await request("/choices", {printer: self.printer()}));
            });
        };
        self.materialChanged = function () {
            self.quality(self.recommended());
            self.qualityChanged();
        };
        self.qualityChanged = () => run("Loading settings…", () => loadFields());
        self.profileChanged = function () {
            const saved = self.profiles().find(p => p.id === self.profile());
            self.name(saved?.name || "");
            if (!saved) {
                self.quality(self.recommended());
                self.qualityChanged();
                return;
            }
            run("Loading profile…", async () => {
                clearFields();
                const s = saved.selection;
                if (!self.catalog()[s.printer]) throw new Error("This printer is unavailable.");
                self.machine(self.catalog()[s.printer].model);
                self.printer(s.printer);
                self.choices(await request("/choices", {printer: s.printer}));
                self.material(s.filament);
                self.quality(s.quality);
                await loadFields(saved.overrides);
                self.cura(saved.cura || []);
            });
        };
        self.save = copy => run("Saving…", async () => {
            const saved = await request("/profiles", {...selection(), id: copy ? "" : self.profile(),
                name: self.name(), overrides: overrides(), cura: self.cura()});
            self.profiles([...self.profiles().filter(p => p.id !== saved.id), saved]);
            self.profile(saved.id);
            self.name(saved.name);
            self.notice("Profile saved.");
        });
        self.remove = function () {
            if (!window.confirm("Delete this saved slicing profile?")) return;
            run("Deleting…", async () => {
                const id = self.profile();
                await OctoPrint.ajax("DELETE", base + "/profiles/" + id);
                self.profiles.remove(p => p.id === id);
                self.profile(undefined);
                self.name("");
                self.quality(self.recommended());
                await loadFields();
            });
        };
        self.importFile = function (_, event) {
            const file = event.target.files[0];
            event.target.value = "";
            if (!file) return;
            if (file.size > 1024 * 1024) {
                self.error("Choose a profile smaller than 1 MB.");
                return;
            }
            run("Reading profile…", async () => {
                const data = await OctoPrint.ajax("POST", base + "/import?" + $.param(selection()), {
                    data: file, processData: false, contentType: "application/octet-stream"
                });
                self.profile(undefined);
                self.name(data.name || file.name.replace(/\.[^.]+$/, ""));
                self.fields().forEach(f => f.value(data.overrides[f.key] ?? f.original));
                self.cura(data.cura || []);
                self.skipped(data.cura ? "" : data.skipped.join(", "));
                self.search("");
                self.notice("Loaded " + Object.keys(data.overrides).length + " slicer settings. Review before saving.");
            });
        };
        self.model.subscribe(invalidate);
        self.slice = () => run("Slicing…", async () => {
            invalidate();
            const model = self.models().find(m => m.id === self.model());
            const {job} = await request("/slice", {...selection(), overrides: overrides(),
                project: model.project, number: model.number});
            while (true) {
                const status = await request("/jobs/" + job);
                if (status.state === "failed") throw new Error(status.error);
                if (status.state === "done") {
                    self.result(status.result);
                    return;
                }
                self.loading(status.progress + "…");
                await new Promise(resolve => setTimeout(resolve, 900));
            }
        });
        self.print = () => run("Checking printer…", async () => {
            const file = await OctoPrint.files.get("local", self.result().path);
            if (!file.gcodeAnalysis?.dimensions) throw new Error("OctoPrint is analyzing the G-code. Try again shortly.");
            if (!files.evaluatePrintDimensions(file, true)) {
                throw new Error("Check the print volume in OctoPrint before starting this job.");
            }
            if (!printer.isReady() || printer.isPrinting() || printer.isPaused()) throw new Error("Printer is busy.");
            if (!window.confirm("Start printing " + file.name + " on " + self.printer() + " with " +
                self.material() + "? Verify the connected printer, nozzle and clear bed before continuing.")) return;
            files.loadFile(file, true);
        });

        $(document).on("aip:slice", function (_, project, number) {
            if (project) pendingModel = project + "/" + number;
            $('#tab_plugin_octoprint_ai_slicer_link a').tab("show");
            refresh();
        });
        self.onTabChange = function (next) {
            if (next === "#tab_plugin_octoprint_ai_slicer") refresh();
        };
        self.onUserLoggedOut = function () {
            pendingModel = null;
            self.profile(undefined);
            self.profiles([]);
            self.models([]);
            self.name("");
            self.machine(undefined);
            self.machineChanged();
        };
        self.onUserLoggedIn = self.onAfterBinding = function () {
            if (location.hash === "#tab_plugin_octoprint_ai_slicer") refresh();
        };
    }

    OCTOPRINT_VIEWMODELS.push({
        construct: SlicerViewModel,
        dependencies: ["loginStateViewModel", "accessViewModel", "printerStateViewModel", "filesViewModel"],
        elements: ["#tab_plugin_octoprint_ai_slicer"]
    });
});
