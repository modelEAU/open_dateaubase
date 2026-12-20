"""The table reference names the rules a table keeps."""

from scripts.doc_generators.markdown_reference import generate_tables_markdown


def test_a_table_lists_its_no_overlap_rules():
    table = {
        "name": "History",
        "columns": [{"name": "History_ID", "logical_type": "integer", "nullable": False}],
        "primary_key": ["History_ID"],
        "no_overlap": [
            {
                "name": "EX_History_NoOverlap",
                "partition_by": ["Subject_ID"],
                "period": ["ValidFrom", "ValidTo"],
                "message": "A subject has one period at a time.",
            }
        ],
    }
    md = generate_tables_markdown({"History": {"table": table}})
    assert (
        "**No overlap** (`EX_History_NoOverlap`): rows sharing `Subject_ID` never have overlapping "
        "periods from `ValidFrom` up to `ValidTo`. A subject has one period at a time." in md
    )
