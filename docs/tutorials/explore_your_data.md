# Explore Your Data

**Visualize Data**, under **Explore** in the sidebar, is where you plot time series, compare lab
and sensor data, record what happened, and trace how a stream was made. The graph fills the
window. The panel beside it has three tabs: **Streams**, **Record** and **Inspect**.

This tutorial walks through a typical session.

## 1. Add streams

In the panel, open **Add a stream** and type part of a parameter, a location, a tag or a
campaign. Choose a stream to plot it. **Filter** narrows the list by campaign, location,
parameter, equipment or type.

A stream joins the plot of one with the same parameter and location; otherwise it gets its own.
Its **⋯** menu moves it to another plot, hides it or removes it.

To work within one campaign, choose it at the top of the page. That sets the period to the
campaign's dates, and limits the streams you can add.

## 2. Choose a period

Use **24 h**, **7 d**, **30 d** or **All**, or type the dates. The first three count back from
the last reading.

| To | Mouse | Keyboard, with the graph focused |
|---|---|---|
| Zoom | wheel | `+` `-` |
| Pan | Shift and drag, or the pan tool | `←` `→` past the edge |
| Show everything | the last tool on the graph | `0` |
| Read values | move over the graph | `←` `→`, and `↑` `↓` to change stream |
| Select a period | drag | Shift with `←` `→` |
| Annotate the selection | **Annotate** | `A` |
| Step through annotations | click one | `[` `]` |
| Clear | **Clear** | `Esc` |

A break in a line is an outage: no readings came in.

## 3. Record what happened

Drag across a period, or click one reading, then choose **Annotate**. Say what it happened to:

- the **stream**, when the data itself is wrong. This writes an annotation;
- the probe, the location, the unit or another thing in the plant, when something happened
  there. This writes an event, and every stream it touches shows it.

Choose a kind, add details if you have any, and select **Record**.

**Change quality code** rewrites the stored code of every reading in the period. It edits the
data, so it asks you to confirm.

## 4. Inspect

Select an annotation, on the graph or in the panel, to read it. Select a stream's name to see
its provenance: where it was, and which streams it was computed from.

## 5. Vectors, matrices and images

When you add one of these, a switch at the top moves between **Series** and its own view: a
heatmap or 3D surface for vectors, a grid at one time or a slice for matrices, and a timeline
with thumbnails for images.

## 6. Export

**Export** builds one zip for the streams and the loaded period: a CSV per stream in UTC, with
its annotations and equipment events, its pedigree and provenance, and a manifest.

## See also

- [Campaigns and Provenance](../architecture/campaigns_and_provenance.md)
- [Processing Lineage](../architecture/processing_lineage.md)
