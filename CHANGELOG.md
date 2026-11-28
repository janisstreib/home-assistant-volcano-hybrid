# Changelog

All notable changes to this integration are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The `Unreleased` section below becomes the release notes of the next tag that
is pushed, so add entries to it as changes land and write them for the people
installing the integration rather than for the commit log. There is no version
to set. See [CONTRIBUTING.md](CONTRIBUTING.md#the-changelog).

This file starts at 1.0.3. Earlier releases are only on the
[GitHub releases page](https://github.com/SavageNL/home-assistant-volcano-hybrid/releases).

## [0.0.9]

### Fixed

- Venty and Veazy: the boost and super boost temperature controls now show
  the real range. These are offsets in °C stacked on the setpoint (1–99), not
  absolute temperatures, and they are capped so that setpoint + boost never
  exceeds the device's 210 °C maximum (super boost leaves room for the boost
  offset that is already set).
- Venty, Veazy and Crafty: the climate entity no longer offers target
  temperatures up to 230 °C. Only the Volcano Hybrid reaches 230 °C; the other
  devices accept 40–210 °C, matching the official S&B web app.
- Crafty and Crafty+ are now detected during discovery. The integration
  required the Crafty service UUIDs to be present in the Bluetooth
  advertisement, but real Crafty devices only advertise the name
  "STORZ&BICKEL" (the service UUIDs only appear after connecting), so the
  device was never offered and never discovered.
- The "Delete device" action on the device page now works instead of always
  failing with "Failed to remove device entry, rejected by integration".
  Deleting the device also removes the config entry, so no leftover entry
  without device or entities remains.
- Venty and Veazy sensors and controls no longer show "unknown" after connecting.
  The status notification length check was too strict and silently dropped every
  status update from the device. The current temperature is now also read from
  the status notification, and the firmware version is parsed correctly (it was
  treating a flags byte as part of the version number).
- The current temperature no longer shows an impossible value (e.g. 3276 °C)
  when the heater is off. Sentinel values from the device are now reported as
  unknown instead.
- Venty and Veazy serial number now shows correctly (e.g. "VYXXXXXX") instead
  of a hex-encoded prefix with a dash.
- Venty and Veazy auto-off countdown is now shown as a read-only sensor (it is
  not writable on these devices). The non-functional number entity is removed.
- Venty and Veazy charging time now defaults to hours in the UI.
- The "current on time" sensor is now only shown for the Volcano Hybrid, since
  the Venty and Veazy do not report the configured auto-off duration it needs.
- Volcano Hybrid target temperature writes now send a 4-byte value as the
  reference app does; the previous 2-byte write could fail silently.
- Volcano Hybrid heater and fan on/off writes now send a zero byte (the on/off
  is determined by which characteristic is written, not the payload value).
- Crafty / Crafty+ heater state, boost and super-boost modes are now parsed
  from the project register instead of being guessed from the battery reading.
  Status register 2 is now parsed for setpoint-reached, vibration and permanent
  Bluetooth. Auto-off writes now send the required security code first.

## [0.0.4]

### Changed

- The integration domain is now `volcano_integration` (was `sb_vaporizer`),
  so Home Assistant shows the Storz & Bickel logo from the brands repository.
  This is a breaking change: existing installations must be removed and
  re-added.

### Added

- An **Auto connect** switch. Turning it off releases the vaporizer so other
  Bluetooth clients (such as the official app) can reach it; commands and the
  reconnect buttons still connect on demand.
- A **(Re)connect after delay** button that stays disconnected long enough for
  the vaporizer to advertise again, so a better Bluetooth path can be picked.
- Options to tune the auto-connect and delayed-reconnect delays.
- A reconfigure flow, so an entry can be pointed at a different vaporizer
  without deleting and re-adding it.
- Downloadable diagnostics for bug reports, with the Bluetooth address and
  serial number redacted. They include the vaporizer's raw status registers
  and error history — the same values the official app's **Analysis** button
  collects for Storz & Bickel support.
- A **Firmware** update entity, reporting whether the vaporizer is running the
  newest firmware this release knows about (currently V01.03). Installing it
  still means using the official web app, so the entity links there rather than
  offering a button. Home Assistant never contacts Storz & Bickel: the version
  is recorded in the integration and refreshed by its maintainers.
- Icons for the entities that do not get one from their device class.

### Fixed

- The periodic update stopped running a few minutes after every connect, which
  is why the current temperature could still freeze on a stale reading. The
  vaporizer stops advertising once something is connected to it, so Home
  Assistant drops it from its Bluetooth address cache, and the update skipped
  itself whenever that lookup came up empty — silently, while the integration
  still showed as connected. It now refreshes over the connection it already
  has. This also restores replaying a command the vaporizer missed.
- The current temperature could stay stuck on an old reading indefinitely. It
  was read only once when connecting and then left entirely to Bluetooth
  notifications, so a single dropped notification was never corrected. The
  periodic update now re-reads it.
- Connecting could hang forever if a command was still pending, leaving the
  integration wedged until Home Assistant was restarted.
- Home Assistant startup no longer waits for the vaporizer. The first connect
  runs in the background, so a device that is off or out of range at boot does
  not delay startup.
- Reconnecting after the vaporizer was powered on leaked Bluetooth connection
  slots until Home Assistant was restarted.
- The climate entity reported 0 °C current, 40 °C target and "off" before it had
  read anything from the vaporizer, and those invented values were stored in the
  recorder as though they were readings. It now reports unknown until the real
  state is known.
- The signal strength sensor now follows advertisements instead of only
  updating on the periodic poll.
- Bluetooth discovery no longer errors on an advertisement that carries no
  name, which it could hit while checking any nearby device.
- Setting up a discovered vaporizer no longer shows a broken "MISSING_VALUE"
  translation instead of "Do you want to set up *name*?".
