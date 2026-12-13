from pathlib import Path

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
