import polars as pl


def get_type_specific_default(dtype: pl.datatypes.DataType) -> str | float | int | None:
    """Return the appropriate padding value based on the column's data type.

    :param dtype: The Polars data type of the column.
    :returns: The padding value based on the type.
        - `""` for string columns.
        - `nan` for float columns.
        - `0` for integer columns.
        - None for unsupported data types.
    """
    if dtype in ("String", pl.Utf8):
        return ""
    if dtype in ("Float64", pl.Float64):
        return float("nan")
    if dtype in ("Int64", pl.Int64):
        return 0
    return None


def merge_dataframes(
    data_modified: pl.DataFrame,
    columns_to_add: pl.DataFrame,
    selected: str,
) -> pl.DataFrame:
    """Merge new columns into the existing dataframe and return the updated dataframe."""
    columns_to_add_combined = pl.concat(columns_to_add, how="horizontal").with_columns(
        pl.lit(selected, dtype=pl.String).alias("datasetid"),
    )

    # Ensure all columns match the order of the modified dataframe
    columns_to_add_combined = columns_to_add_combined.with_columns(
        [
            pl.Series(
                col,
                [get_type_specific_default(data_modified[col].dtype)]
                * len(columns_to_add_combined),
            )
            for col in data_modified.columns
            if col not in columns_to_add_combined.columns
        ],
    ).select(data_modified.columns)

    return pl.concat([data_modified, columns_to_add_combined], how="vertical")
