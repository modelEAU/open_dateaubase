"""SQL snippets that build channels, steps and lineage edges in tenancy test databases."""

from __future__ import annotations

# Interfaces I1 and I2, a value channel on each, and a step with its inputs.
BASE = """
INSERT INTO dbo.Organization (Name) VALUES (N'Org');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.DataAcquisitionSystem (Name) VALUES (N'DAS');
INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) SELECT DataAcquisitionSystem_ID, N'I1' FROM dbo.DataAcquisitionSystem;
INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) SELECT DataAcquisitionSystem_ID, N'I2' FROM dbo.DataAcquisitionSystem;
INSERT INTO dbo.ProcessingStep (Name, ExecutedDateTime) VALUES (N'S1', '2026-01-01'), (N'S2', '2026-01-02');
"""


def _ref(other):
    """A channel by tag, or ``~Step`` for the channel produced by that step."""
    if other is None:
        return "NULL"
    if other.startswith("~"):
        return (
            "(SELECT Stream_ID FROM dbo.Channel WHERE ProducedByStep_ID ="
            f" (SELECT ProcessingStep_ID FROM dbo.ProcessingStep WHERE Name = N'{other[1:]}'))"
        )
    return f"(SELECT Stream_ID FROM dbo.Channel WHERE TagName = N'{other}')"


def channel(name, *, interface=None, kind=1, parent=None, step=None, legacy=False):
    """INSERT of one channel (and its stream) in a script.

    A channel produced by ``step`` has no tag, except in a v2.7.0 database
    (``legacy``), where it is named ``name``.
    """
    iface = "NULL" if interface is None else f"(SELECT SignalInterface_ID FROM dbo.SignalInterface WHERE Name = N'{interface}')"
    stp = "NULL" if step is None else f"(SELECT ProcessingStep_ID FROM dbo.ProcessingStep WHERE Name = N'{step}')"
    tag = "NULL" if step is not None and not legacy else f"N'{name}'"
    return (
        "INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1);"
        "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, ChannelKind_ID, ParentChannel_ID, ProducedByStep_ID)"
        f" SELECT MAX(Stream_ID), {iface}, {tag}, {kind}, {_ref(parent)}, {stp} FROM dbo.Stream;"
    )


def edge(step, source):
    return (
        "INSERT INTO dbo.ProcessingLineage (ProcessingStep_ID, Stream_ID)"
        f" SELECT (SELECT ProcessingStep_ID FROM dbo.ProcessingStep WHERE Name = N'{step}'), {_ref(source)};"
    )


VALUE_AND_STATUS = channel("v1", interface="I1") + channel("v2", interface="I2")
