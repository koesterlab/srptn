"""Select a workflow and edit the configuration and tables for an Analysis."""

import subprocess
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl
import streamlit as st
from snakedeploy.providers import Local, get_provider
from snakelit.editor.config import schema_config
from snakelit.editor.table_schema import coerce_frame, table_errors
from snakelit.types import Ref
from snakelit.utils import table
from snakelit.utils.yaml import load as load_yaml
from snakelit.version_picker import repository_picker, version_picker

from srptn.common.components.data_editor import data_editor
from srptn.common.data import Address, DataStore
from srptn.common.data.entities.analysis import WorkflowManager


def _refs(url: str, kind: str):
    """Read advertised tags/branches, fetching history only for the commit picker."""
    if kind == "commit":
        with TemporaryDirectory() as repo:
            subprocess.run(
                ["git", "clone", "--bare", "--filter=tree:0", "--", url, repo],
                capture_output=True,
                check=True,
            )
            history = subprocess.check_output(
                ["git", "-C", repo, "log", "--all", "--format=%H%x09%ct%x09%s"],
                text=True,
            )
        for line in history.splitlines():
            sha, timestamp, subject = line.split("\t", 2)
            yield Ref(
                kind,
                sha,
                sha,
                datetime.fromtimestamp(int(timestamp), timezone.utc),
                subject,
            )
        return
    prefix = "refs/tags/" if kind == "tag" else "refs/heads/"
    output = subprocess.check_output(
        ["git", "ls-remote", "--sort=-version:refname", "--", url, prefix + "*"],
        text=True,
    )
    refs = dict(line.split("\t")[::-1] for line in output.splitlines())
    for name, sha in refs.items():
        if not name.endswith("^{}"):
            yield Ref(kind, name.removeprefix(prefix), refs.get(name + "^{}", sha))


def workflow_selector(
    address: Address, data_store: DataStore
) -> WorkflowManager | None:
    url = repository_picker([], key="workflow-meta")
    if not url:
        return None
    try:
        provider = get_provider(url)
    except Exception as error:
        st.error(str(error))
        return None
    tag = branch = commit = None
    if not isinstance(provider, Local):
        if not url.startswith("https://"):
            st.error("Enter an HTTPS repository URL.")
            return None
        ref = version_picker(
            None, lambda kind: _refs(url, kind), key=f"workflow-refs:{url}"
        )
        if ref is None:
            return None
        tag = ref.name if ref.kind == "tag" else None
        branch = ref.name if ref.kind == "branch" else None
        commit = ref.sha
    manager = WorkflowManager(url, tag, branch, data_store, address, commit)
    if manager == st.session_state.get("workflow-deployed"):
        return manager
    if st.button("Deploy"):
        manager.store()
        for key in list(st.session_state):
            if key.startswith("workflow-config-"):
                del st.session_state[key]
        st.session_state["workflow-deployed"] = manager
        return manager
    return None


def _table_paths(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _table_paths(item)
    elif isinstance(value, list):
        for item in value:
            yield from _table_paths(item)
    elif isinstance(value, str) and Path(value).suffix.lower() in (
        ".tsv",
        ".csv",
        ".xlsx",
    ):
        yield value


def workflow_editor(manager: WorkflowManager) -> bool:
    """Keep accepted edits in the analysis draft until Store is clicked."""
    state = st.session_state
    if "workflow-config-bytes" not in state:
        state["workflow-config-bytes"] = manager.config_path.read_bytes()
    contents = state["workflow-config-bytes"]
    errors = []

    def open_sheet(path):
        if path in state.get("workflow-config-paths", []):
            state["workflow-config-sheet"] = path
        else:
            st.info(f"No table editor for {path}")

    updated = schema_config(
        contents,
        errors,
        manager.get_schema("config"),
        key="workflow-config-editor",
        edit_file=open_sheet,
    )
    config = (
        load_yaml((updated if updated is not None else contents).decode(), errors)
        if not errors
        else None
    )
    if not errors and not isinstance(config, dict):
        errors.append("Workflow configuration must be a YAML mapping.")
    if errors:
        for error in errors:
            st.error(error)
        return False
    if updated is not None:
        state["workflow-config-bytes"] = updated

    paths = list(dict.fromkeys(_table_paths(config)))
    state["workflow-config-paths"] = paths
    if not paths:
        return True
    if state.get("workflow-config-sheet") not in paths:
        state.pop("workflow-config-sheet", None)
    selected = st.selectbox(
        "Edit a workflow table", paths, index=None, key="workflow-config-sheet"
    )
    root = manager.data_path.resolve()
    for path in paths:
        target = (root / path).resolve()
        if not target.is_relative_to(root):
            st.error(f"Table is outside the deployed workflow: {path}")
            return False
        key = f"workflow-config-table:{path}"
        if f"{key}-data" not in state:
            frame = table.load(target, infer=True, errors=errors)
            if frame is None:
                continue
            if "datasetid" not in frame.columns:
                frame = frame.with_columns(datasetid=pl.lit(""))
            state[f"{key}-data"] = frame
            state[f"{key}-schema"] = manager.get_schema(target.stem)
        if path == selected:
            data_editor(key)

        schema = state[f"{key}-schema"] or {}
        frame = state[f"{key}-data"]
        issues = []
        # The editor infers List(Null) when every list in a column is empty.
        coerced, _ = coerce_frame(
            frame.cast({pl.List(pl.Null): pl.List(pl.String)}), schema, issues
        )
        if issues:
            errors.extend(f"{path}: {issue}" for issue in issues)
            continue
        frame = state[f"{key}-data"] = coerced
        validated = frame
        if "datasetid" in frame.columns and "datasetid" not in schema.get(
            "properties", {}
        ):
            validated = frame.drop("datasetid")
        issues.extend(table_errors(validated, schema))
        for field in schema.get("required", []):
            if frame.is_empty() or field not in frame.columns:
                issues.append(f"Required column '{field}' has no values.")
        errors.extend(f"{path}: {issue}" for issue in issues)
    for error in errors:
        st.error(error)
    return not errors
