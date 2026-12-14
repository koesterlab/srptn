import json
from pathlib import Path

import polars as pl
from snakelit.utils import table

from snakelit.utils.yaml import load
from streamlit.testing.v1 import AppTest


def test_new_analysis_stores_edited_config_and_sheet(tmp_path, monkeypatch):
    page = Path("src/srptn/pages/3 New Analysis.py").resolve()
    monkeypatch.syspath_prepend(str(page.parents[1]))
    monkeypatch.chdir(tmp_path)
    repo = tmp_path / "source"
    (repo / "config").mkdir(parents=True)
    (repo / "workflow" / "schemas").mkdir(parents=True)
    (repo / "workflow/Snakefile").write_text("rule all:\n    input: []\n")
    (repo / "config/config.yaml").write_text(
        "name: initial\nsamples: config/samples.tsv\n"
    )
    (repo / "config/samples.tsv").write_text("sample\nS1\n")
    (repo / "workflow/schemas/config.schema.yaml").write_text(
        "type: object\nrequired: [name]\nproperties: {name: {type: string}}\n"
    )

    at = AppTest.from_file(str(page)).run()
    at.text_input("workflow-meta-category-0").set_value("demo").run()
    at.text_input("workflow-meta-name").set_value("run").run()
    at.text_area("workflow-meta-description").set_value("Test analysis").run()
    at.text_input("workflow-meta-url").set_value(str(repo)).run()
    next(b for b in at.button if b.label == "Deploy").click().run()
    assert not at.exception
    at.text_input("workflow-config-editor-name").set_value("").run()
    assert at.error and next(b for b in at.button if b.label == "Store").disabled
    at.text_input("workflow-config-editor-name").set_value("edited").run()
    at.radio("workflow-config-editor-editor-mode").set_value("Text Editor").run()
    at.selectbox("workflow-config-sheet").select("config/samples.tsv").run()
    assert not at.exception
    table_key = "workflow-config-table:config/samples.tsv-editor"
    at.text_input(f"{table_key}-new-column").set_value("batch").run()
    at.button(f"{table_key}-add-column").click().run()
    assert not at.exception and not at.error
    next(b for b in at.button if b.label == "Store").click().run()
    assert not at.exception
    config_dir = tmp_path / "datastore/data/koesterlab/analysis/demo/run/config"
    assert load((config_dir / "config.yaml").read_text())["name"] == "edited"
    assert "batch" in (config_dir / "samples.tsv").read_text().splitlines()[0].split(
        "\t"
    )
    assert (repo / "config/samples.tsv").read_text() == "sample\nS1\n"


def test_store_validates_unopened_tables_and_preserves_array_cells(tmp_path):
    from srptn.common.data import Address
    from srptn.common.data.entities.analysis import Analysis, WorkflowManager
    from srptn.common.data.fs import FSDataStore

    manager = WorkflowManager(
        "",
        None,
        None,
        FSDataStore(tmp_path, tmp_path / "meta"),
        Address("owner", Analysis, [], "run"),
    )
    manager.config_dir.mkdir(parents=True)
    manager.schema_dir.mkdir(parents=True)
    paths = ["config/first.csv", "config/second.tsv"]
    manager.config_dir.joinpath("config.yaml").write_text(json.dumps({"tables": paths}))
    values = ['quoted "value"', "comma, tab\t", "中文"]
    source = pl.DataFrame(
        {"id": ["s1", "s2", "s3"], "tags": [json.dumps(values), "[]", None]}
    )
    source = source.with_columns(empty=pl.lit("[]"))
    for path in paths:
        target = manager.data_path / path
        schema = {
            "required": ["id"],
            "properties": {
                "id": {"type": "string"},
                "tags": {"type": "array"},
                "empty": {"type": "array"},
            },
        }
        (manager.schema_dir / f"{target.stem}.schema.json").write_text(
            json.dumps(schema)
        )
        frame = source if path == paths[0] else source.head(0)
        target.write_bytes(table.dump(frame, target.suffix))

    at = AppTest.from_string("""
import streamlit as st
from srptn.common.components.workflows import workflow_editor
manager = st.session_state["manager"]
st.button("Store", key="store", disabled=not workflow_editor(manager),
          on_click=manager.update_configs_from_session_state)
""")
    at.session_state["manager"] = manager
    at.run()
    assert not at.exception
    assert at.button("store").disabled
    assert any(
        paths[1] in error.value and "Required column" in error.value
        for error in at.error
    )

    first = f"workflow-config-table:{paths[0]}-data"
    second = f"workflow-config-table:{paths[1]}-data"
    at.session_state[second] = at.session_state[first]
    at.session_state[first] = at.session_state[first].with_columns(
        pl.Series("id", [["s1", "extra"], ["s2"], ["s3"]])
    )
    at.selectbox("workflow-config-sheet").select(paths[0]).run()
    assert not at.exception and at.button("store").disabled
    assert at.session_state[first]["id"].to_list()[0] == ["s1", "extra"]
    at.selectbox("workflow-config-sheet").select(paths[1]).run()
    assert at.button("store").disabled

    at.session_state[first] = at.session_state[first].with_columns(
        pl.Series("id", [["s1"], ["s2"], ["s3"]])
    )
    at.run()
    assert not at.exception and not at.button("store").disabled
    assert at.session_state[first]["id"].to_list() == ["s1", "s2", "s3"]
    at.button("store").click().run()
    assert not at.exception
    for key, path in zip((first, second), paths):
        assert at.session_state[key].schema["tags"] == pl.List(pl.String)
        assert at.session_state[key].schema["empty"] == pl.List(pl.String)
        saved = table.load(manager.data_path / path)
        assert saved["empty"].to_list() == ["[]"] * 3
        cells = saved["tags"].to_list()
        assert [json.loads(cell) if cell is not None else None for cell in cells] == [
            values,
            [],
            None,
        ]
