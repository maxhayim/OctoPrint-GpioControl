# OctoPrint GPIO Control

GPIO Control adds a sidebar with on/off buttons. You can add as many buttons as you want that will control each device connected to your Raspberry Pi.

Very useful if you want to add some electronic/improvements to your printer.

![GpioControl](assets/sidebar.png)
![GpioControl](assets/settings.png)

## Setup

Install via the bundled [Plugin Manager](https://docs.octoprint.org/en/master/bundledplugins/pluginmanager.html)
or manually using this URL:

    https://github.com/catgiggle/OctoPrint-GpioControl/archive/master.zip

## Configuration

Just add correct GPIO configuration:

- select icon using icon picker (or typing manually) for better identification
- type name for your device connected to GPIO
- type pin number according to BCM numeration - for more details please [visit this page](https://pinout.xyz/)
- select if device is driven for low or high state of GPIO
    - _active high_ means that device is **on for high state** of GPIO and **off for low state**
    - _active low_ means that device is **on for low state** of GPIO and **off for high state**
- select if device should be on or off by default eg. after startup
- select the output type
    - _On/Off_ switches the GPIO fully on or off
    - _Dimmable (PWM)_ adds a brightness slider in the sidebar, for LED strips driven through a MOSFET.
      Set the PWM frequency (500 Hz works well for LEDs), the brightness used when switched on and the
      brightness curve (_Perceptual_ makes the slider steps look even, _Linear_ is the raw duty cycle)

### Automatic switching

Each output can switch itself on and off:

- **Schedule**: on at one time and off at another every day, in the Raspberry Pi's local time.
  The window may cross midnight, e.g. on at 22:00 and off at 06:00.
- **On while printing**: on when a print starts (and while it is paused), back to the schedule when it
  finishes, fails or is cancelled. Without a schedule the output turns off when the print ends.

The schedule only switches when its desired state changes, so the ON and OFF buttons still work:
an output switched on by hand at night stays on until the next scheduled change. The schedule is
checked every 30 seconds. Saving the settings applies the schedule right away.
