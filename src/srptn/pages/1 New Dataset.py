import polars as pl
import polars.selectors as cs
import streamlit as st
from snakelit.utils import table

from srptn.common.components.categories import category_editor
from srptn.common.components.descriptions import desc_editor
from srptn.common.data import Address
from srptn.common.data.entities.dataset import Dataset
from srptn.common.data.fs import FSDataStore

owner = "koesterlab"
data_store = FSDataStore()

categories = category_editor("new_dataset-meta")
dataset_name = st.text_input("Dataset name")

address = Address(owner, Dataset, categories=categories, name=dataset_name)
if data_store.has_entity(address):
    st.error(f"Dataset {address} already exists")
    st.stop()

desc = desc_editor("new_dataset-meta")

files = st.file_uploader("Files", accept_multiple_files=True)

multi_file = len(files) > 1

sheet = st.file_uploader("Sample Sheet") if multi_file else None

if sheet:
    errors = []
    sheet = table.load(sheet, infer=True, errors=errors)
    if errors:
        st.error(errors[0])
        st.stop()

    sheet = sheet.with_columns([pl.col(pl.Utf8).str.strip_chars()])

    st.text("Sample sheet")
    st.dataframe(sheet)

    for f in files:
        if not sheet.select(pl.any_horizontal((cs.string() == f.name).any())).item():
            st.error(f"Uploaded file {f.name} not found in sample sheet")
            st.stop()

meta_files = st.file_uploader("Metadata files", accept_multiple_files=True)

store = st.button(
    "Store",
    disabled=not desc or not files or (multi_file and sheet is None),
)

if store:
    Dataset(
        address=address,
        desc=desc,
        sheet=sheet,
        data_files=files,
        meta_files=meta_files,
    ).store(data_store)
    st.success(f"Stored {len(files)} files in {address}")
