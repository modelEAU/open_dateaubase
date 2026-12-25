# Ingest Lab Results

A lab session is one experiment: its samples (one per bottle), the numbers measured on them and the pictures taken of them. You can enter it on the **Insert Lab Data** page or post it to the API. Either way it is stored whole, or not at all.

## On the Insert Lab Data page

1. Choose how to start: **New**, **From panel** (the panel's series are filled in) or **Add to existing** (results are appended to an experiment already recorded).
2. Set the **Laboratory** and the **Analysis date and time**. They are stored on every result of the session. The analysis time follows the experiment's date and time, in the timezone you picked, until you type your own; after that it stays as typed. A series that already names a laboratory keeps its own; the session laboratory covers the series that name none.
3. Assign lab series. The table shows each series with its laboratory. **Add Lab Series** creates a series, optionally with a laboratory. Results are stored in exactly the series shown here.
4. Fill in the bottle list of each sampling point. A row is a bottle: give it a label and a start time. Rows with the same label are replicates of one sample. Type the measured values in the series columns. A sampling point that only has picture series has just the sample-description columns.
5. For each picture series, upload the image files and pick the bottle each one shows: a row of that sampling point's list, or a sample already on record. With several bottles on offer nothing is chosen for you, and a picture whose bottle was removed from the list waits for a new choice; submitting is blocked until every picture has a bottle. Series that differ only by laboratory show the laboratory in their names. A row that has a description and a picture but no number still creates its sample.
6. Submit. Everything on screen is sent in one request. If it fails, nothing is recorded and everything you typed stays. Submitting the same session again records nothing and tells you it is already recorded.

Bottles that start at the same time need their own labels; the page asks for them. A label is at most 100 characters.

Sending a bottle that is already recorded is refused with a message naming the bottle (label and start time) and saying nothing was added. A bottle that was recorded earlier with its label only in the description counts as the same bottle.

## API endpoints

```bash
POST /api/v1/ingest/lab           # JSON: numbers only
POST /api/v1/ingest/lab-session   # multipart: numbers and pictures
```

`/ingest/lab-session` takes the same request as a JSON form field named `payload`, plus the image files in `images`. Each picture names its file by `image_index` (its position among the files).

```json
{
  "name": "Inlet routine 2026-03-02",
  "experiment_datetime": "2026-03-02T12:00:00Z",
  "samples": [
    {"sampling_point_id": 3, "sample_datetime_start": "2026-03-02T08:00:00Z", "identifier": "bottle-A"}
  ],
  "measurements": [
    {
      "analysis_series_id": 10, "parameter_id": 11, "unit_id": 1, "series_name": "NH4",
      "sample_index": 0, "value": 24.5, "laboratory_id": 1,
      "analysis_datetime": "2026-03-02T14:30:00Z"
    }
  ],
  "pictures": [
    {"analysis_series_id": 12, "image_index": 0, "sample_index": 0}
  ]
}
```

- `analysis_series_id` stores a result in that series. The parameter, sampling point, unit and laboratory you give must agree with it, otherwise the request is refused. Without it, the series is found or created from the identity fields.
- A sample is either one on record (`sample_id`) or one of the request's `samples` (`sample_index`).
- Send `experiment_id` instead of `name` and `experiment_datetime` to add to an existing experiment.
- Sending a session again returns 409 and adds nothing.

## See also

- [Lab Data](../architecture/lab_data.md)
- [Lab Panels and Results](../tutorials/lab_panel_and_results.md)
