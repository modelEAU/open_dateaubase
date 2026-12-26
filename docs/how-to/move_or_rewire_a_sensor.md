# Move or Rewire a Sensor

Use **Move a Sensor** to put a sensor at another sampling point (*Change Location*)
or to connect it to another signal interface or port (*Change Wiring*). Both are
recorded in history tables, so the sensor's earlier place and wiring stay on record.

## What you choose

- **Date and time** of the change, in the timezone you pick. A date at or before
  the start of an existing period, or inside a closed one, is refused with a
  sentence naming the current place or interface and since when; nothing is
  changed. A date in the future is accepted: the change is saved at once and
  counts for readings from that date on. Lists that show where a sensor is now,
  or how it is wired now (the channel list, for one), already show the new place
  or wiring.
- **Port** (wiring only). When the interface has ports you must pick one, or
  *No port*. *No port* wires the sensor to the interface as a whole: channels
  that have a port are then no longer read as this sensor's. An interface without
  ports is not asked for one.
- **Campaign** (location only). Optional.
- **Equipment event** (optional). It starts at the time of the change. Choose
  whether it happened at one moment (the default), lasted until a later time, or
  is still going on. Readings recorded with it are offered for the channels
  connected to the sensor from that moment: after a rewire, the channels of the
  new interface and port.

## What happens when you confirm

The change, its event and its readings are saved in one request: all of it, or
none. Repeating a change that is already in place is refused.

Stored readings are not rewritten. Which sensor and which place a reading
belongs to is worked out from the history periods whenever it is read. Before you
confirm, the review step counts the stored readings dated from the change on
that will be read differently: for a move, those that change place; for a
rewire, those that stop being this sensor's and those that start to be. Readings
on a shared interface whose channel has no port cannot be tied to one sensor;
they are listed separately and not counted. Processed series derived from the
sensor's channels follow the sensor too, but are not counted.

When a sensor takes a port on which another sensor is still on record, the
channels tied to that port go to the sensor whose wiring began last.

If the save is refused, the review step stays open with everything you entered,
and says why.

## From the API

`POST /api/v1/equipment/{id}/rewire` and `POST /api/v1/equipment/{id}/relocate`
take an optional `event` with `readings` and `curves`. Unknown fields are
refused, in the readings, references, curves and coefficients as well. The
rewire body names its notes `note`; the relocate body names them `notes`. A
repeated or impossible date answers `409`; an interface, port or sampling point
that does not exist (or a port that belongs to another interface) answers `422`. Two changes to one sensor at the same time are applied one after
the other: the second is checked against what the first left.

The counts come from `GET /api/v1/equipment/{id}/rewire-preview` (`signal_interface_id`,
`valid_from`, optional `signal_interface_port_id`) and
`GET /api/v1/equipment/{id}/relocate-preview` (`sampling_point_id`, `valid_from`).
They refuse a change the same way the change itself would. `event_channels`
lists the channels readings can be given for at the time of the change, with
their parameter and unit.
