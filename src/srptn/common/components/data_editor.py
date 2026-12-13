from pathlib import Path

import polars as pl
import streamlit as st
from snakelit.editor.table import create_form
from snakelit.editor.table_schema import coerce_frame, table_errors
from snakelit.utils import table
from streamlit_ace import THEMES, st_ace

from srptn.common.utils.polars_utils import get_type_specific_default, merge_dataframes


def clear_data(key: str) -> None:
    """Clear all rows of the dataframe.

    :param key: The key for the Streamlit session state.
    """

    def clear(data: pl.DataFrame) -> None:
        st.session_state[f"{key}-data"] = pl.DataFrame(schema=data.schema)

    st.button(
        "",
        icon=":material/mop:",
        help="Clear all entries",
        key=f"{key}-clear_data_button",
        on_click=clear,
        args=(st.session_state[f"{key}-data"],),
    )


def custom_upload(key: str) -> None:
    """Upload a custom configuration file and replace the dataframe.

    :param key: The key for the Streamlit session state.
    """

    with st.popover("", icon=":material/upload:", help="Upload a config"):
        uploaded_file = st.file_uploader(
            "Choose a file",
            type=("xlsx", "tsv", "csv"),
            key=f"{key}-custom_upload_field",
        )
        if st.button(
            "Confirm", key=f"{key}-custom_upload_button", disabled=uploaded_file is None
        ):
            errors = []
            frame = table.load(uploaded_file, infer=True, errors=errors)
            if frame is not None:
                if "datasetid" not in frame.columns:
                    frame = frame.with_columns(datasetid=pl.lit(""))
                st.session_state[f"{key}-data"] = frame
            for error in errors:
                st.error(error)


def data_editor(key: str) -> None:
    upload, fill, clear = st.columns(3)
    with upload:
        custom_upload(key)
    with fill:
        data_fill(key)
    with clear:
        clear_data(key)
    process_user_code(key)
    dataset_ids = list(st.session_state.get("workflow-meta-datasets-sheets", {}))
    schema = st.session_state[f"{key}-schema"]
    errors = []
    edited = create_form(
        st.session_state[f"{key}-data"],
        schema,
        key=f"{key}-editor",
        errors=errors,
        column_config={
            "datasetid": st.column_config.SelectboxColumn(
                "datasetid", options=dataset_ids
            )
        },
    )
    edited, _ = coerce_frame(edited, schema or {}, errors)
    st.session_state[f"{key}-data"] = edited
    validated = edited
    if "datasetid" in edited.columns and "datasetid" not in (schema or {}).get(
        "properties", {}
    ):
        validated = edited.drop("datasetid")
    errors.extend(table_errors(validated, schema))
    for field in (schema or {}).get("required", []):
        if edited.is_empty() or field not in edited.columns:
            errors.append(f"Required column '{field}' has no values.")
    st.session_state[f"{key}-errors"] = errors
    for error in errors:
        st.error(error)


def generate_from_to_fields(
    idx: int,
    from_col: str,
    to_col: str,
    key: str,
    data_selected: pl.DataFrame,
) -> tuple[str]:
    """Generate UI for selecting 'From' and 'To' column pairs."""
    cols = st.columns([3, 3, 1])
    with cols[0]:
        st.text("From")
    with cols[1]:
        st.text("To")
    cols = st.columns([3, 3, 1])
    with cols[0]:
        from_col_val = st.selectbox(
            "From",
            options=data_selected.columns,
            index=data_selected.columns.index(from_col)
            if from_col in data_selected.columns
            else 0,
            key=f"{key}-fill_column_select-{idx}",
            label_visibility="collapsed",
        )
    with cols[1]:
        to_col_val = st.text_input(
            "To",
            to_col,
            key=f"{key}-fill_column_alias-{idx}",
            label_visibility="collapsed",
        )
    with cols[2]:
        st.button(
            "",
            key=f"{key}-remove-{idx}",
            on_click=lambda: st.session_state[f"{key}-fill_pairs"].pop(idx),
            icon=":material/remove:",
        )
    return from_col_val, to_col_val


def add_new_from_to_field(key: str, data_selected: pl.DataFrame) -> None:
    """Add a new 'From-To' field pair to the session state."""
    next_idx = st.session_state[f"{key}-next_col_idx"]
    next_col = data_selected.columns[next_idx]
    st.session_state[f"{key}-fill_pairs"].append((next_col, next_col))
    st.session_state[f"{key}-next_col_idx"] = (next_idx + 1) % len(
        data_selected.columns,
    )


def prepare_fill_pairs(key: str, data_selected: pl.DataFrame) -> None:
    """Initialize the 'fill_pairs' and related session state variables."""
    if f"{key}-fill_pairs" not in st.session_state:
        default_col = data_selected.columns[0]
        st.session_state[f"{key}-fill_pairs"] = [(default_col, default_col)]
        st.session_state[f"{key}-next_col_idx"] = 1


def validate_and_cast_columns(
    data_selected: pl.DataFrame,
    data_modified: pl.DataFrame,
    from_col: str,
    to_col: str,
) -> pl.DataFrame:
    """Validate and cast columns as necessary."""
    column_to_add = data_selected.select(pl.col(from_col).alias(to_col))
    if to_col in data_modified.columns:
        if data_modified.schema[to_col] != column_to_add.schema[to_col]:
            st.warning(f"Column '{to_col}' has a different type")
            try:
                column_to_add = column_to_add.cast(data_modified.schema[to_col])
            except pl.InvalidOperationError:
                st.error(
                    f"Failed to cast column '{from_col}' to match the existing '{to_col}' type",
                )
                st.stop()
    else:
        col_type = data_selected[from_col].dtype
        default_value = get_type_specific_default(col_type)
        new_column = pl.Series(
            to_col,
            [default_value] * len(data_modified),
            dtype=col_type,
        )
        data_modified = data_modified.with_columns(new_column)
    return column_to_add


def data_fill(key: str) -> None:
    """Fill the configuration file with data from a selected dataset."""
    with st.popover("", icon=":material/library_add:"):
        selected = None
        if "workflow-meta-datasets-sheets" in st.session_state:
            dataset = st.session_state.get("workflow-meta-datasets-sheets")
            if dataset:
                selected = st.selectbox(
                    "Select a dataset",
                    options=list(dataset),
                    key=f"{key}-fill_data_select",
                )
        if selected:
            data_selected = dataset[selected]
            data_modified = st.session_state[f"{key}-data"].clone()

            prepare_fill_pairs(key, data_selected)
            fill_pairs = st.session_state[f"{key}-fill_pairs"]

            for i, (from_col, to_col) in enumerate(fill_pairs):
                fill_pairs[i] = generate_from_to_fields(
                    i,
                    from_col,
                    to_col,
                    key,
                    data_selected,
                )

            st.button(
                "",
                key=f"{key}-add_next",
                on_click=lambda: add_new_from_to_field(key, data_selected),
                icon=":material/add:",
            )

            columns_to_add = []
            for from_col, to_col in fill_pairs:
                column_to_add = validate_and_cast_columns(
                    data_selected,
                    data_modified,
                    from_col,
                    to_col,
                )
                columns_to_add.append(column_to_add)

            if columns_to_add:
                data_modified = merge_dataframes(
                    data_modified,
                    columns_to_add,
                    selected,
                )

            st.dataframe(
                data_modified,
                height=250,
                use_container_width=True,
                key=f"{key}-fill_preview_window",
            )

            if st.button("Confirm", key=f"{key}-fill_button"):
                st.session_state[f"{key}-data"] = data_modified.clone()


def execute_custom_code(
    data: pl.DataFrame,
    key: str,
    user_code: str,
    mode: str,
) -> pl.DataFrame | None:
    """Execute custom code provided by the user on the dataframe.

    :param data: The dataframe on which the custom code will be executed.
    :param user_code: The custom code to execute on the dataframe.
    :param mode: The mode to determine whether the result should be applied or returned.
    :return: The dataframe after the custom code has been executed, or None if mode is 'apply'.
    """
    user_code = "import polars as pl\nimport numpy as np\n" + user_code
    local_vars = {
        Path(path).stem: st.session_state[f"workflow-config-table:{path}-data"]
        for path in st.session_state.get("workflow-config-paths", [])
        if f"workflow-config-table:{path}" != key
        and f"workflow-config-table:{path}-data" in st.session_state
    }

    local_vars["df"] = data
    exec(user_code, {}, local_vars)
    data = local_vars.get("df", data)
    if not isinstance(data, pl.DataFrame):
        st.error("The returned object is not a Polars DataFrame.")
        return None
    if mode == "apply":
        st.session_state[f"{key}-data"] = data
        return None
    return data


def process_user_code(key: str) -> None:
    """Modify the dataframe using user-provided Python code.

    :param key: The key for the Streamlit session state that identifies the data.
    """
    with st.expander(
        "Advanced table modification",
        expanded=True,
    ):
        acestring = "# The table is available as df: pl.DataFrame\n# All other tables are accessible through their file name\n"

        c1, c2 = st.columns([3.25, 1])
        with c1:
            user_code = st_ace(
                acestring,
                auto_update=False,
                language="python",
                height=300,
                theme=c2.selectbox(
                    "Theme",
                    options=THEMES,
                    index=35,
                    key=f"{key}-color_theme",
                ),
                font_size=c2.slider(
                    "Font size",
                    5,
                    24,
                    14,
                    key=f"{key}-font_size_slider",
                ),
                key=f"{key}-st_ace",
            )
        no_import = True
        if "import " in user_code:
            for line in user_code.splitlines():
                if line.strip().startswith("import"):
                    no_import = False
                    st.error("Remove line with 'import' as no imports are allowed.")
                    break
        col1, col2 = c2.columns(2)
        with col1:
            preview = st.button(
                "",
                key=f"{key}-advanced_manipulation_preview_config",
                disabled=not no_import,
                icon=":material/pageview:",
                help="Preview the changes",
            )
        with col2:
            st.button(
                "",
                key=f"{key}-advanced_manipulation_apply_config",
                disabled=not no_import,
                icon=":material/publish:",
                help="Apply the changes",
                on_click=execute_custom_code,
                args=(
                    st.session_state[f"{key}-data"],
                    key,
                    user_code,
                    "apply",
                ),
            )
        if preview:
            preview_data = st.session_state[f"{key}-data"].clone()
            # returned again as preview_data does not need to be placed in session state
            preview_data = execute_custom_code(preview_data, key, user_code, "preview")
            st.dataframe(
                preview_data,
                use_container_width=True,
                key=f"{key}-advanced_manipulation_preview_window",
            )
            for message in table_errors(
                preview_data, st.session_state[f"{key}-schema"]
            ):
                st.error(message)
