/*
 * View model for OctoPrint-GpioControl
 *
 * Author: Damian Wójcik
 * License: AGPLv3
 */
$(function () {
    function GpioControlViewModel(parameters) {
        var self = this;
        self.settings = parameters[0];
        self.loginState = parameters[1];
        self.access = parameters[2];
        self.gpioButtons = ko.observableArray();
        self.gpioConfigurations = ko.observableArray();

        var CONFIGURATION_DEFAULTS = {
            output_type: "onoff",
            pwm_frequency: 500,
            default_brightness: 100,
            gamma: 2.2,
            schedule_enabled: false,
            schedule_on: "08:00",
            schedule_off: "22:00",
            on_while_printing: false,
        };

        // summary line for the sidebar, e.g. "Auto on 08:00–22:00 · while printing"
        self.automationSummary = function (item) {
            var parts = [];
            if (item.schedule_enabled && item.schedule_on && item.schedule_off) {
                parts.push(item.schedule_on + "\u2013" + item.schedule_off);
            }
            if (item.on_while_printing) {
                parts.push("while printing");
            }
            return parts.length ? "Auto on " + parts.join(" \u00b7 ") : "";
        };

        // configurations saved by older versions lack the PWM fields
        self.loadConfigurations = function () {
            var configurations = self.settings.settings.plugins.gpiocontrol.gpio_configurations.slice(0);
            configurations.forEach(function (configuration) {
                Object.keys(CONFIGURATION_DEFAULTS).forEach(function (key) {
                    if (configuration[key] === undefined) {
                        configuration[key] = ko.observable(CONFIGURATION_DEFAULTS[key]);
                    }
                });
            });
            self.gpioConfigurations(configurations);
        };

        self.canControl = ko.pureComputed(function () {
            return self.loginState.hasPermission(self.access.permissions.PLUGIN_GPIOCONTROL_CONTROL);
        });

        self.onBeforeBinding = function () {
            self.loadConfigurations();
            self.updateGpioButtons();
        };

        self.onSettingsShown = function () {
            self.loadConfigurations();
            self.updateIconPicker();
        };

        self.onSettingsHidden = function () {
            self.loadConfigurations();
            self.updateGpioButtons();
        };

        self.onSettingsBeforeSave = function () {
            self.settings.settings.plugins.gpiocontrol.gpio_configurations(self.gpioConfigurations.slice(0));
        };

        self.onUserPermissionsChanged =
            self.onUserLoggedIn =
            self.onUserLoggedOut =
                function () {
                    self.updateGpioButtons();
                };

        self.onDataUpdaterPluginMessage = function (plugin, data) {
            if (plugin === "gpiocontrol" && data && data.refresh) {
                self.updateGpioButtons();
            }
        };

        self.addGpioConfiguration = function () {
            self.gpioConfigurations.push({
                pin: 0,
                icon: "fas fa-plug",
                name: "",
                active_mode: "active_high",
                default_state: "default_off",
                output_type: "onoff",
                pwm_frequency: 500,
                default_brightness: 100,
                gamma: 2.2,
                schedule_enabled: false,
                schedule_on: "08:00",
                schedule_off: "22:00",
                on_while_printing: false,
            });
            self.updateIconPicker();
        };

        self.removeGpioConfiguration = function (configuration) {
            self.gpioConfigurations.remove(configuration);
        };

        self.updateIconPicker = function () {
            $('.iconpicker').each(function (index, item) {
                $(item).iconpicker({
                    placement: "bottomLeft",
                    hideOnSelect: true,
                });
            });
        };

        self.updateGpioButtons = function () {
            self.gpioButtons(ko.toJS(self.gpioConfigurations).map(function (item) {
                return {
                    icon: item.icon,
                    name: item.name,
                    automation: self.automationSummary(item),
                    current_state: "unknown",
                    dimmable: false,
                    brightness: ko.observable(0),
                }
            }));

            if (!self.loginState.hasPermission(self.access.permissions.PLUGIN_GPIOCONTROL_STATUS)) {
                return;
            }

            OctoPrint.simpleApiGet("gpiocontrol", {data: {details: "true"}}).then(function (states) {
                self.gpioButtons().forEach(function (item, index) {
                    var details = states[index] || {};
                    var dimmable = !!details.dimmable;
                    self.gpioButtons.replace(item, {
                        icon: item.icon,
                        name: item.name,
                        automation: item.automation,
                        current_state: details.state,
                        dimmable: dimmable,
                        brightness: ko.observable(dimmable ? (details.brightness || details.last_brightness || 0) : 0),
                    });
                });
            });
        };

        self.setGpioBrightness = function (button) {
            var brightness = parseInt(button.brightness(), 10);
            if (isNaN(brightness)) {
                return;
            }
            OctoPrint.simpleApiCommand("gpiocontrol", "setGpioBrightness", {
                id: self.gpioButtons.indexOf(button),
                brightness: brightness,
            }).then(function () {
                self.updateGpioButtons();
            });
        };

        self.turnGpioOn = function () {
            OctoPrint.simpleApiCommand("gpiocontrol", "turnGpioOn", {id: self.gpioButtons.indexOf(this)}).then(function () {
                self.updateGpioButtons();
            });
        }

        self.turnGpioOff = function () {
            OctoPrint.simpleApiCommand("gpiocontrol", "turnGpioOff", {id: self.gpioButtons.indexOf(this)}).then(function () {
                self.updateGpioButtons();
            });
        }
    }

    OCTOPRINT_VIEWMODELS.push({
        construct: GpioControlViewModel,
        dependencies: ["settingsViewModel", "loginStateViewModel", "accessViewModel"],
        elements: ["#settings_plugin_gpiocontrol", "#sidebar_plugin_gpiocontrol_wrapper"]
    });
});
