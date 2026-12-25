# Move or Rewire a Sensor

Use **Move a Sensor** to put a sensor at another sampling point (*Change Location*)
or to connect it to another signal interface or port (*Change Wiring*). Both are
recorded in history tables, so the sensor's earlier place and wiring stay on record.

## What you choose

- **Date and time** of the change, in the timezone you pick. A date at or before
  the start of an existing period, or inside a closed one, is refused with a
  sentence naming the current place or interface and since when; nothing is
  changed. A date in the future is accepted and takes effect then.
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
they are listed separately and not counted.

## From the API

`POST /api/v1/equipment/{id}/rewire` and `POST /api/v1/equipment/{id}/relocate`
take an optional `event` with `readings` and `curves`. Unknown fields are
refused. The rewire body names its notes `note`; the relocate body names them
`notes`. A repeated or impossible date answers `409`.

The counts come from `GET /api/v1/equipment/{id}/rewire-preview` (`signal_interface_id`,
`valid_from`, optional `signal_interface_port_id`) and
`GET /api/v1/equipment/{id}/relocate-preview` (`sampling_point_id`, `valid_from`).
They refuse a change the same way the change itself would.
