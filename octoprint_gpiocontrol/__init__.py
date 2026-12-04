# coding=utf-8
from __future__ import absolute_import, print_function
from octoprint.access import READONLY_GROUP, USER_GROUP
from octoprint.access.permissions import Permissions

import threading

import octoprint.plugin
import flask
import RPi.GPIO as GPIO

OUTPUT_ONOFF = "onoff"
OUTPUT_PWM = "pwm"

DEFAULT_PWM_FREQUENCY = 500
DEFAULT_BRIGHTNESS = 100
# perceived brightness is roughly power^(1/2.2): with this curve the slider
# positions look evenly spaced to the eye. 1.0 means linear (raw duty cycle).
DEFAULT_GAMMA = 2.2


def _clamp(value, low, high):
    return max(low, min(high, value))


class GpioControlPlugin(
    octoprint.plugin.StartupPlugin,
    octoprint.plugin.ShutdownPlugin,
    octoprint.plugin.TemplatePlugin,
    octoprint.plugin.AssetPlugin,
    octoprint.plugin.SettingsPlugin,
    octoprint.plugin.SimpleApiPlugin,
    octoprint.plugin.RestartNeedingPlugin,
):
    mode = None

    def __init__(self):
        # pin -> RPi.GPIO PWM object, for outputs configured as dimmable
        self._pwm = {}
        # pin -> current brightness 0..100 (0 = off)
        self._brightness = {}
        # pin -> last brightness above 0, restored by "ON"
        self._last_brightness = {}
        # pins that have been set up as outputs; reading any other pin raises
        self._configured = set()
        self._lock = threading.RLock()

    def get_additional_permissions(self):
        return [
            dict(
                key="STATUS",
                name="Read GPIO status",
                description="Allows to read the current state of the configured GPIOs",
                roles=["status"],
                default_groups=[USER_GROUP, READONLY_GROUP],
            ),
            dict(
                key="CONTROL",
                name="Control GPIOs",
                description="Allows to switch the configured GPIOs on and off and to set their brightness",
                roles=["control"],
                permissions=["PLUGIN_GPIOCONTROL_STATUS"],
                default_groups=[USER_GROUP],
            ),
        ]

    def on_startup(self, *args, **kwargs):
        GPIO.setwarnings(False)

        self.mode = GPIO.getmode()

        if self.mode is None:
            self.mode = GPIO.BCM
            GPIO.setmode(self.mode)

        self._logger.info("Detected GPIO mode: {}".format(self.mode))

    def is_template_autoescaped(self):
        return True

    def get_template_configs(self):
        return [
            dict(type="settings", custom_bindings=True),
            dict(
                type="sidebar",
                custom_bindings=True,
                template="gpiocontrol_sidebar.jinja2",
                icon="map-signs",
                styles_wrapper=["display: none"],
                data_bind="visible: loginState.hasPermissionKo(access.permissions.PLUGIN_GPIOCONTROL_STATUS)",
            ),
        ]

    def get_assets(self):
        return dict(
            js=["js/gpiocontrol.js", "js/fontawesome-iconpicker.min.js"],
            css=["css/gpiocontrol.css", "css/fontawesome-iconpicker.min.css"],
        )

    def get_settings_defaults(self):
        return dict(gpio_configurations=[])

    # ~~ configuration helpers

    @staticmethod
    def _output_type(configuration):
        return configuration.get("output_type") or OUTPUT_ONOFF

    @staticmethod
    def _pwm_frequency(configuration):
        try:
            frequency = float(configuration.get("pwm_frequency") or DEFAULT_PWM_FREQUENCY)
        except (TypeError, ValueError):
            frequency = DEFAULT_PWM_FREQUENCY
        return frequency if frequency > 0 else DEFAULT_PWM_FREQUENCY

    @staticmethod
    def _default_brightness(configuration):
        try:
            brightness = int(configuration.get("default_brightness", DEFAULT_BRIGHTNESS))
        except (TypeError, ValueError):
            brightness = DEFAULT_BRIGHTNESS
        brightness = _clamp(brightness, 0, 100)
        return brightness if brightness > 0 else DEFAULT_BRIGHTNESS

    @staticmethod
    def _gamma(configuration):
        try:
            gamma = float(configuration.get("gamma", DEFAULT_GAMMA))
        except (TypeError, ValueError):
            gamma = DEFAULT_GAMMA
        return _clamp(gamma, 1.0, 4.0)

    @staticmethod
    def _describe(configuration):
        description = "{},{}".format(configuration["active_mode"], configuration["default_state"])
        if GpioControlPlugin._output_type(configuration) == OUTPUT_PWM:
            description += ",pwm@{}Hz,gamma {}".format(
                GpioControlPlugin._pwm_frequency(configuration), GpioControlPlugin._gamma(configuration)
            )
        return description

    # ~~ output handling

    def _write_digital(self, configuration, pin, on):
        if configuration["active_mode"] == "active_low":
            GPIO.output(pin, GPIO.LOW if on else GPIO.HIGH)
        else:
            GPIO.output(pin, GPIO.HIGH if on else GPIO.LOW)

    def _set_brightness(self, configuration, pin, brightness):
        brightness = _clamp(int(brightness), 0, 100)

        with self._lock:
            pwm = self._pwm.get(pin)
            if pwm is None:
                return

            power = 100.0 * (brightness / 100.0) ** self._gamma(configuration)

            # an active low output is lit while the pin is low
            duty_cycle = 100.0 - power if configuration["active_mode"] == "active_low" else power
            pwm.ChangeDutyCycle(duty_cycle)

            self._brightness[pin] = brightness
            if brightness > 0:
                self._last_brightness[pin] = brightness

    def _setup_output(self, configuration, pin):
        GPIO.setup(pin, GPIO.OUT)
        self._configured.add(pin)

        default_on = configuration["default_state"] == "default_on"

        if self._output_type(configuration) == OUTPUT_PWM:
            with self._lock:
                pwm = GPIO.PWM(pin, self._pwm_frequency(configuration))
                idle_duty_cycle = 100 if configuration["active_mode"] == "active_low" else 0
                pwm.start(idle_duty_cycle)
                self._pwm[pin] = pwm
                self._brightness[pin] = 0
                self._last_brightness[pin] = self._default_brightness(configuration)

            if default_on:
                self._set_brightness(configuration, pin, self._default_brightness(configuration))
        else:
            self._write_digital(configuration, pin, default_on)

    def _release_output(self, pin):
        self._configured.discard(pin)

        with self._lock:
            pwm = self._pwm.pop(pin, None)
            self._brightness.pop(pin, None)
            self._last_brightness.pop(pin, None)

        if pwm is not None:
            try:
                pwm.stop()
            except Exception:
                self._logger.exception("Could not stop PWM on GPIO{}".format(pin))

    def _state(self, configuration, pin):
        if pin < 0:
            return ""

        # requests can arrive before on_after_startup has set the pins up
        if pin not in self._configured:
            return "unknown"

        if self._output_type(configuration) == OUTPUT_PWM and pin in self._pwm:
            return "on" if self._brightness.get(pin, 0) > 0 else "off"

        if configuration["active_mode"] == "active_low":
            return "off" if GPIO.input(pin) else "on"

        return "on" if GPIO.input(pin) else "off"

    def _details(self, configuration, pin):
        details = dict(state=self._state(configuration, pin), dimmable=False)

        if self._output_type(configuration) == OUTPUT_PWM and pin in self._pwm:
            details.update(
                dimmable=True,
                brightness=self._brightness.get(pin, 0),
                last_brightness=self._last_brightness.get(pin, DEFAULT_BRIGHTNESS),
            )

        return details

    # ~~ lifecycle

    def on_settings_save(self, data):
        for configuration in self._settings.get(["gpio_configurations"]):
            self._logger.info(
                "Cleaned GPIO{}: {} ({})".format(configuration["pin"], self._describe(configuration), configuration["name"])
            )

            pin = self.get_pin_number(int(configuration["pin"]))

            if pin > 0:
                self._release_output(pin)
                GPIO.cleanup(pin)

        octoprint.plugin.SettingsPlugin.on_settings_save(self, data)

        for configuration in self._settings.get(["gpio_configurations"]):
            self._logger.info(
                "Reconfigured GPIO{}: {} ({})".format(configuration["pin"], self._describe(configuration), configuration["name"])
            )

            pin = self.get_pin_number(int(configuration["pin"]))

            if pin > 0:
                self._setup_output(configuration, pin)

    def on_after_startup(self):
        for configuration in self._settings.get(["gpio_configurations"]):
            self._logger.info(
                "Configured GPIO{}: {} ({})".format(configuration["pin"], self._describe(configuration), configuration["name"])
            )

            pin = self.get_pin_number(int(configuration["pin"]))

            if pin != -1:
                self._setup_output(configuration, pin)

    def on_shutdown(self):
        for pin in list(self._pwm.keys()):
            self._release_output(pin)

    # ~~ API

    def is_api_protected(self):
        return True

    def get_api_commands(self):
        return dict(
            turnGpioOn=["id"],
            turnGpioOff=["id"],
            getGpioState=["id"],
            setGpioBrightness=["id", "brightness"],
        )

    def on_api_command(self, command, data):
        permissions = {
            "getGpioState": Permissions.PLUGIN_GPIOCONTROL_STATUS,
            "turnGpioOn": Permissions.PLUGIN_GPIOCONTROL_CONTROL,
            "turnGpioOff": Permissions.PLUGIN_GPIOCONTROL_CONTROL,
            "setGpioBrightness": Permissions.PLUGIN_GPIOCONTROL_CONTROL,
        }

        permission = permissions.get(command)

        if permission is None or not permission.can():
            flask.abort(403)

        configurations = self._settings.get(["gpio_configurations"])

        try:
            configuration = configurations[int(data["id"])]
        except (ValueError, TypeError, IndexError):
            flask.abort(400, description="Unknown GPIO id")

        pin = self.get_pin_number(int(configuration["pin"]))
        dimmable = self._output_type(configuration) == OUTPUT_PWM and pin in self._pwm

        if command == "getGpioState":
            return flask.jsonify(self._state(configuration, pin))
        elif command == "turnGpioOn":
            if pin > 0:
                self._logger.info("Turned on GPIO{}".format(configuration["pin"]))

                if dimmable:
                    self._set_brightness(
                        configuration, pin, self._last_brightness.get(pin, self._default_brightness(configuration))
                    )
                else:
                    self._write_digital(configuration, pin, True)
        elif command == "turnGpioOff":
            if pin > 0:
                self._logger.info("Turned off GPIO{}".format(configuration["pin"]))

                if dimmable:
                    self._set_brightness(configuration, pin, 0)
                else:
                    self._write_digital(configuration, pin, False)
        elif command == "setGpioBrightness":
            if not dimmable:
                flask.abort(400, description="GPIO is not configured as dimmable (PWM)")

            try:
                brightness = int(round(float(data["brightness"])))
            except (TypeError, ValueError):
                flask.abort(400, description="brightness must be a number between 0 and 100")

            brightness = _clamp(brightness, 0, 100)
            self._logger.info("Set GPIO{} brightness to {}%".format(configuration["pin"], brightness))
            self._set_brightness(configuration, pin, brightness)

            return flask.jsonify(self._details(configuration, pin))

    def on_api_get(self, request):
        if not Permissions.PLUGIN_GPIOCONTROL_STATUS.can():
            flask.abort(403)

        configurations = self._settings.get(["gpio_configurations"])
        pins = [self.get_pin_number(int(configuration["pin"])) for configuration in configurations]

        # ?details=true returns objects with brightness information, the default
        # stays a plain list of "on"/"off" strings for existing API clients
        if request.values.get("details") in ("1", "true", "yes"):
            return flask.jsonify([self._details(c, p) for c, p in zip(configurations, pins)])

        return flask.jsonify([self._state(c, p) for c, p in zip(configurations, pins)])

    def get_update_information(self):
        return dict(
            gpiocontrol=dict(
                displayName="GPIO Control",
                displayVersion=self._plugin_version,
                type="github_release",
                user="maxhayim",
                repo="OctoPrint-GpioControl",
                current=self._plugin_version,
                pip="https://github.com/maxhayim/OctoPrint-GpioControl/archive/{target_version}.zip",
            )
        )

    PIN_MAPPINGS = [-1, -1, 3, 5, 7, 29, 31, 26, 24, 21, 19, 23, 32, 33, 8, 10, 36, 11, 12, 35, 38, 40, 15, 16, 18, 22, 37, 13]

    def get_pin_number(self, pin):
        if 2 <= pin <= 27:
            if self.mode == GPIO.BCM:
                return pin

            if self.mode == GPIO.BOARD:
                return self.PIN_MAPPINGS[pin]

        return -1


__plugin_name__ = "GPIO Control"
__plugin_pythoncompat__ = ">=3.7,<4"


def __plugin_load__():
    global __plugin_implementation__
    __plugin_implementation__ = GpioControlPlugin()

    global __plugin_hooks__
    __plugin_hooks__ = {
        "octoprint.plugin.softwareupdate.check_config": __plugin_implementation__.get_update_information,
        "octoprint.access.permissions": __plugin_implementation__.get_additional_permissions,
    }
