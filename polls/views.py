import logging
from datetime import date
from random import Random
from time import perf_counter

from django.db import DatabaseError, connection, transaction
from django.shortcuts import render


logger = logging.getLogger(__name__)

FLIGHT_LOCATIONS = ["Remington", "ACRE", "TPAC", "Pinney", "Waterman"]
FLIGHT_CAMERAS = ["sonya7r3", "hasblad1d20c", "micasenserededgep", "djixt2", "flirc5"]
FLIGHT_PROJECTS = ["SOYGEN", "CORNWATCH", "STRESSMAP", "CANOPYSCAN"]
FLIGHT_OPERATORS = ["AerialLab", "FieldScope", "SkyHarvest", "CropSignal", "AgriVista"]
FLIGHT_VARIANTS = ["north", "south", "east", "west", "central", "ridge", "delta"]
DEMO_FLIGHT_COUNT = 250
UI_TABLE_ROW_LIMIT = 50
PAGE_SIZE_OPTIONS = [10, 25, 50, 100]
MANAGED_TABLES = [
    "Flights",
    "Outputs",
    "Geotiffs",
    "Thermal",
    "RGB_plot_seperated",
    "VegBW",
    "shapefile",
    "RawIMG",
    "Measurement_Diagrams",
]
FLIGHT_UI_PLACEHOLDER_ROWS = [
    {
        "Flight_ID": 1,
        "Date": "2025-05-12",
        "Location": "Remington",
        "Camera": "sonya7r3",
        "Project": "SOYGEN",
        "Output_Id": 1,
        "Geo_ID": 1,
        "Measurement_ID": 1,
        "Shape_id": 1,
        "Raw_id": 1,
    },
    {
        "Flight_ID": 2,
        "Date": "2024-08-03",
        "Location": "ACRE",
        "Camera": "hasblad1d20c",
        "Project": "CORNWATCH",
        "Output_Id": 2,
        "Geo_ID": 2,
        "Measurement_ID": 2,
        "Shape_id": 2,
        "Raw_id": 2,
    },
    {
        "Flight_ID": 3,
        "Date": "2025-09-18",
        "Location": "TPAC",
        "Camera": "micasenserededgep",
        "Project": "STRESSMAP",
        "Output_Id": 3,
        "Geo_ID": 3,
        "Measurement_ID": 3,
        "Shape_id": 3,
        "Raw_id": 3,
    },
]

FLIGHT_INTEGER_FIELDS = {
    "flight_id",
    "output_id",
    "geo_id",
    "measurement_id",
    "shape_id",
    "raw_id",
}
FLIGHT_FIELD_LABELS = {
    "flight_id": "Flight ID",
    "date": "Date",
    "location": "Location",
    "camera": "Camera",
    "project": "Project",
    "output_id": "Output ID",
    "geo_id": "Geo ID",
    "measurement_id": "Measurement ID",
    "shape_id": "Shape ID",
    "raw_id": "Raw ID",
}


def _flight_form_defaults():
    return {
        "flight_id": "",
        "date": "",
        "location": "",
        "camera": "",
        "project": "",
        "output_id": "",
        "geo_id": "",
        "measurement_id": "",
        "shape_id": "",
        "raw_id": "",
    }


def _flight_form_from_post(post_data):
    return {
        key: post_data.get(key, "").strip()
        for key in _flight_form_defaults()
    }


def _validate_flight_form(form_data):
    errors = []
    for field_name, label in FLIGHT_FIELD_LABELS.items():
        if not form_data.get(field_name):
            errors.append(f"{label} is required.")

    if form_data.get("date") and not _is_iso_date(form_data["date"]):
        errors.append("Date must use YYYY-MM-DD format.")

    for field_name in FLIGHT_INTEGER_FIELDS:
        raw_value = form_data.get(field_name)
        if raw_value and not raw_value.isdigit():
            errors.append(f"{FLIGHT_FIELD_LABELS[field_name]} must be a whole number.")

    return errors


def _format_form_errors(errors):
    return " ".join(errors)


def _get_viewable_tables():
    return MANAGED_TABLES


def _get_table_columns(table_name):
    with connection.cursor() as cursor:
        description = connection.introspection.get_table_description(cursor, table_name)
    return [column.name for column in description]


def _build_table_filter(columns, search_term):
    if not search_term:
        return "", []

    if ".." in search_term:
        return "", []

    search_value = f"%{search_term}%"
    where_clause = " OR ".join(
        f"CAST({connection.ops.quote_name(column)} AS TEXT) LIKE %s"
        for column in columns
    )
    return f" WHERE {where_clause}", [search_value] * len(columns)


def _parse_range_query(search_term):
    if ".." not in search_term:
        return None

    start_value, end_value = (part.strip() for part in search_term.split("..", 1))
    if not start_value or not end_value:
        return None
    return start_value, end_value


def _value_matches_range(value, start_value, end_value):
    if value is None:
        return False

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            start_number = float(start_value)
            end_number = float(end_value)
        except ValueError:
            return False
        return min(start_number, end_number) <= value <= max(start_number, end_number)

    text_value = str(value).strip()
    if _is_iso_date(text_value):
        if not (
            _is_iso_date(start_value)
            and _is_iso_date(end_value)
        ):
            return False
        lower_bound, upper_bound = sorted([start_value, end_value])
        return lower_bound <= text_value <= upper_bound

    return False


def _row_matches_search(row, search_term):
    if not search_term:
        return True

    range_query = _parse_range_query(search_term)
    if range_query:
        start_value, end_value = range_query
        return any(_value_matches_range(value, start_value, end_value) for value in row)

    search_value = search_term.lower()
    return any(search_value in str(value).lower() for value in row)


def _coerce_page_size(raw_value):
    try:
        page_size = int(raw_value)
    except (TypeError, ValueError):
        page_size = UI_TABLE_ROW_LIMIT
    if page_size not in PAGE_SIZE_OPTIONS:
        page_size = UI_TABLE_ROW_LIMIT
    return page_size


def _coerce_page_number(raw_value):
    try:
        page_number = int(raw_value)
    except (TypeError, ValueError):
        page_number = 1
    return max(1, page_number)


def _build_table_stats(columns, matching_rows, current_page, page_size):
    total_matches = len(matching_rows)
    total_pages = max(1, (total_matches + page_size - 1) // page_size) if page_size else 1
    current_page = min(current_page, total_pages)
    start_index = (current_page - 1) * page_size
    end_index = min(start_index + page_size, total_matches)

    numeric_stats = []
    for column_index, column_name in enumerate(columns):
        numeric_values = [
            value
            for value in (row[column_index] for row in matching_rows)
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        ]
        if not numeric_values:
            continue

        numeric_stats.append(
            {
                "column": column_name,
                "min": min(numeric_values),
                "max": max(numeric_values),
                "avg": round(sum(numeric_values) / len(numeric_values), 2),
            }
        )
        if len(numeric_stats) == 3:
            break

    return {
        "total_matches": total_matches,
        "current_page": current_page,
        "total_pages": total_pages,
        "start_row": start_index + 1 if total_matches else 0,
        "end_row": end_index,
        "numeric_stats": numeric_stats,
    }


def _fetch_table_rows_for_ui(table_name, search_term="", page_size=UI_TABLE_ROW_LIMIT, page_number=1):
    if table_name not in _get_viewable_tables():
        table_name = "Flights"

    try:
        columns = _get_table_columns(table_name)
        where_clause, query_params = _build_table_filter(columns, search_term)
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT * FROM {connection.ops.quote_name(table_name)}{where_clause}",
                query_params,
            )
            matching_rows = cursor.fetchall()
            if _parse_range_query(search_term):
                matching_rows = [
                    row for row in matching_rows
                    if _row_matches_search(row, search_term)
                ]
            stats = _build_table_stats(columns, matching_rows, page_number, page_size)
            start_index = (stats["current_page"] - 1) * page_size
            end_index = start_index + page_size
            return {
                "columns": columns,
                "rows": matching_rows[start_index:end_index],
                "stats": stats,
            }
    except DatabaseError:
        if table_name == "Flights":
            flights = [row.copy() for row in FLIGHT_UI_PLACEHOLDER_ROWS]
            columns = list(FLIGHT_UI_PLACEHOLDER_ROWS[0].keys())
            matching_rows = [
                tuple(row[column] for column in columns)
                for row in flights
                if _row_matches_search(tuple(row[column] for column in columns), search_term)
            ]
            stats = _build_table_stats(columns, matching_rows, page_number, page_size)
            start_index = (stats["current_page"] - 1) * page_size
            end_index = start_index + page_size
            return {
                "columns": columns,
                "rows": matching_rows[start_index:end_index],
                "stats": stats,
            }
        return {
            "columns": [],
            "rows": [],
            "stats": {
                "total_matches": 0,
                "current_page": 1,
                "total_pages": 1,
                "start_row": 0,
                "end_row": 0,
                "numeric_stats": [],
            },
        }

def _add_flight_record(form_data):
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO Flights (
                    Flight_ID, Date, Location, Camera, Project,
                    Output_Id, Geo_ID, Measurement_ID, Shape_id, Raw_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    form_data["flight_id"],
                    form_data["date"],
                    form_data["location"],
                    form_data["camera"],
                    form_data["project"],
                    form_data["output_id"],
                    form_data["geo_id"],
                    form_data["measurement_id"],
                    form_data["shape_id"],
                    form_data["raw_id"],
                ],
            )
            return f"Flight {form_data['flight_id']} added successfully."


def _update_flight_record(form_data):
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE Flights
                SET Date = %s,
                    Location = %s,
                    Camera = %s,
                    Project = %s,
                    Output_Id = %s,
                    Geo_ID = %s,
                    Measurement_ID = %s,
                    Shape_id = %s,
                    Raw_id = %s
                WHERE Flight_ID = %s
                """,
                [
                    form_data["date"],
                    form_data["location"],
                    form_data["camera"],
                    form_data["project"],
                    form_data["output_id"],
                    form_data["geo_id"],
                    form_data["measurement_id"],
                    form_data["shape_id"],
                    form_data["raw_id"],
                    form_data["flight_id"],
                ],
            )
            if cursor.rowcount == 0:
                return f"Flight {form_data['flight_id']} was not found."
            return f"Flight {form_data['flight_id']} updated successfully."


def _delete_flight_record(flight_id):
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM Flights WHERE Flight_ID = %s", [flight_id])
            if cursor.rowcount == 0:
                return f"Flight {flight_id} was not found."
            return f"Flight {flight_id} deleted successfully."


def flight_manager(request):
    dataset_status = _ensure_demo_dataset()
    search_term = request.GET.get("search", "").strip()
    selected_table = request.GET.get("table", "Flights").strip()
    page_size = _coerce_page_size(request.GET.get("page_size", UI_TABLE_ROW_LIMIT))
    page_number = _coerce_page_number(request.GET.get("page", 1))
    message = ""
    error = ""
    flight_form = _flight_form_defaults()
    delete_flight_id = ""

    if selected_table not in _get_viewable_tables():
        selected_table = "Flights"

    if request.method == "POST":
        action = request.POST.get("action", "").strip()
        selected_table = request.POST.get("table", selected_table).strip()
        page_size = _coerce_page_size(request.POST.get("page_size", page_size))
        page_number = _coerce_page_number(request.POST.get("page", page_number))
        if selected_table not in _get_viewable_tables():
            selected_table = "Flights"

        if action in {"add_flight", "update_flight"}:
            flight_form = _flight_form_from_post(request.POST)
            form_errors = _validate_flight_form(flight_form)
            if form_errors:
                error = _format_form_errors(form_errors)
            else:
                try:
                    if action == "add_flight":
                        message = _add_flight_record(flight_form)
                    else:
                        message = _update_flight_record(flight_form)
                except DatabaseError:
                    logger.exception("Flight write failed.")
                    error = "Flight could not be saved. Check the field values and try again."
        elif action == "delete_flight":
            delete_flight_id = request.POST.get("delete_flight_id", "").strip()
            if not delete_flight_id:
                error = "Enter a Flight ID to delete."
            elif not delete_flight_id.isdigit():
                error = "Flight ID must be a whole number."
            else:
                try:
                    message = _delete_flight_record(delete_flight_id)
                except DatabaseError:
                    logger.exception("Flight delete failed.")
                    error = "Flight could not be deleted. Check the Flight ID and try again."

        search_term = request.POST.get("search", search_term).strip()
    elif dataset_status["seeded"]:
        message = (
            f"Demo dataset generated: {dataset_status['row_count']} flights "
            f"in {dataset_status['elapsed_seconds']:.2f} seconds."
        )

    table_data = _fetch_table_rows_for_ui(selected_table, search_term, page_size, page_number)
    stats = table_data["stats"]

    context = {
        "search_term": search_term,
        "selected_table": selected_table,
        "viewable_tables": _get_viewable_tables(),
        "page_size": page_size,
        "page_size_options": PAGE_SIZE_OPTIONS,
        "current_page": stats["current_page"],
        "previous_page": max(1, stats["current_page"] - 1),
        "next_page": min(stats["total_pages"], stats["current_page"] + 1),
        "message": message,
        "error": error,
        "flight_form": flight_form,
        "delete_flight_id": delete_flight_id,
        "table_columns": table_data["columns"],
        "table_rows": table_data["rows"],
        "table_stats": stats,
    }
    return render(request, "polls/flight_manager.html", context)


def _is_iso_date(value):
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _ensure_flight_schema():
    with connection.cursor() as cursor:
        for statement in _flight_schema_statements():
            cursor.execute(statement)


def _flight_schema_statements():
    return [
        """
        CREATE TABLE IF NOT EXISTS Outputs (
            Output_id INTEGER PRIMARY KEY,
            Bundle TEXT,
            Clip_mosaics TEXT,
            Colormap_GLI TEXT,
            Colormap_veg TEXT,
            fix_BL TEXT,
            fix_BR TEXT,
            fix_TL TEXT,
            Fix_TR TEXT,
            Plot_summary TEXT,
            Plot_data TEXT,
            Plot_layout_diagram TEXT,
            Reference_clip_mosaics TEXT,
            Reference_clip_mosaic_measurement_zone TEXT,
            Reference_clip_mosaic_vegetation_cover TEXT,
            Report TEXT,
            Plot_layout TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS Geotiffs (
            Geo_ID INTEGER PRIMARY KEY,
            Low_res_enhanced_orthomosaic_tfw TEXT,
            ACRE_low_res_enhanced_orthomosaic_tif TEXT,
            Low_res_orthomosaic_tfw TEXT,
            Low_res_orthomosaic_tif TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS Thermal (
            T_ID INTEGER PRIMARY KEY,
            row INTEGER,
            range INTEGER,
            Clip TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS RGB_plot_seperated (
            P_ID INTEGER PRIMARY KEY,
            row INTEGER,
            range INTEGER,
            Clip TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS VegBW (
            V_ID INTEGER PRIMARY KEY,
            row INTEGER,
            range INTEGER,
            Clip TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS shapefile (
            Shape_id INTEGER PRIMARY KEY,
            Plot_grid TEXT,
            Outline_dbf TEXT,
            Outline_prj TEXT,
            Outline_shp TEXT,
            Outline_shx TEXT,
            Polygons_prj TEXT,
            Polygons_shp TEXT,
            Polygons_shx TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS RawIMG (
            Raw_ID INTEGER PRIMARY KEY,
            IMG TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS Measurement_Diagrams (
            Measurement_ID INTEGER PRIMARY KEY,
            T_ID INTEGER,
            P_ID INTEGER,
            V_ID INTEGER
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS Flights (
            Flight_ID INTEGER PRIMARY KEY,
            Date TEXT,
            Location TEXT,
            Camera TEXT,
            Project TEXT,
            Output_Id INTEGER,
            Geo_ID INTEGER,
            Measurement_ID INTEGER,
            Shape_id INTEGER,
            Raw_id INTEGER
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_flights_OID ON Flights(Output_Id);",
        "CREATE INDEX IF NOT EXISTS idx_flights_location ON Flights(Location);",
    ]


def _random_flight_date(index):
    rng = Random(20260331 + index)
    year = 2023 + (index % 4)
    month = rng.randint(1, 12)
    day = rng.randint(1, 28)
    return date(year, month, day).isoformat()


def _flight_slug(location, project, flight_id):
    return f"{location.lower()}_{project.lower()}_{flight_id:03d}"


def _ensure_demo_dataset():
    started_at = perf_counter()
    logger.info("Checking demo dataset.")
    _ensure_flight_schema()

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM Flights")
            row_count = cursor.fetchone()[0]
    except DatabaseError:
        row_count = 0

    if row_count == 0:
        logger.info("Flights table is empty. Seeding demo dataset.")
        seeded_rows = _seed_flight_schema()
        elapsed = perf_counter() - started_at
        logger.info("Demo dataset ready. Seeded %s flights in %.2fs.", seeded_rows, elapsed)
        return {
            "seeded": True,
            "row_count": seeded_rows,
            "elapsed_seconds": elapsed,
        }

    elapsed = perf_counter() - started_at
    logger.info(
        "Demo dataset already present with %s flights. Checked in %.2fs.",
        row_count,
        elapsed,
    )
    return {
        "seeded": False,
        "row_count": row_count,
        "elapsed_seconds": elapsed,
    }


def _seed_flight_schema():
    rng = Random(20260331)

    _ensure_flight_schema()

    with transaction.atomic():
        with connection.cursor() as cursor:
            for table_name in MANAGED_TABLES:
                cursor.execute(f"DELETE FROM {connection.ops.quote_name(table_name)}")

            output_rows = []
            geotiff_rows = []
            thermal_rows = []
            rgb_rows = []
            veg_rows = []
            shapefile_rows = []
            raw_rows = []
            measurement_rows = []
            flight_rows = []

            for flight_id in range(1, DEMO_FLIGHT_COUNT + 1):
                location = rng.choice(FLIGHT_LOCATIONS)
                camera = rng.choice(FLIGHT_CAMERAS)
                project = rng.choice(FLIGHT_PROJECTS)
                flight_date = _random_flight_date(flight_id)
                slug = _flight_slug(location, project, flight_id)
                row_value = rng.randint(1, 64)
                range_value = rng.randint(1, 32)
                operator = rng.choice(FLIGHT_OPERATORS)
                variant = rng.choice(FLIGHT_VARIANTS)
                capture_height = rng.randint(20, 120)
                overlap = rng.randint(65, 92)
                thermal_suffix = rng.choice(["canopy", "stress", "reference", "soil"])
                rgb_suffix = rng.choice(["overview", "subplot", "stitched", "ortho"])
                veg_suffix = rng.choice(["ndvi", "gli", "mask", "binary"])
                asset_prefix = f"{slug}_{operator.lower()}_{variant}"

                output_id = flight_id
                geo_id = flight_id
                measurement_id = flight_id
                shape_id = flight_id
                raw_id = flight_id
                thermal_id = flight_id
                plot_id = flight_id
                veg_id = flight_id

                output_rows.append(
                    (
                        output_id,
                        f"outputs/{project.lower()}/{asset_prefix}/bundle_{capture_height}m.zip",
                        f"outputs/{project.lower()}/{asset_prefix}/clip_mosaics_{variant}.tif",
                        f"outputs/{project.lower()}/{asset_prefix}/colormap_gli_{overlap}.png",
                        f"outputs/{project.lower()}/{asset_prefix}/colormap_veg_{overlap}.png",
                        f"outputs/{project.lower()}/{asset_prefix}/fix_bl_{row_value}.tif",
                        f"outputs/{project.lower()}/{asset_prefix}/fix_br_{row_value}.tif",
                        f"outputs/{project.lower()}/{asset_prefix}/fix_tl_{range_value}.tif",
                        f"outputs/{project.lower()}/{asset_prefix}/fix_tr_{range_value}.tif",
                        f"outputs/{project.lower()}/{asset_prefix}/plot_summary_{flight_date}.xlsx",
                        f"outputs/{project.lower()}/{asset_prefix}/plot_data_{flight_id:04d}.csv",
                        f"outputs/{project.lower()}/{asset_prefix}/plot_layout_{variant}.pdf",
                        f"outputs/{project.lower()}/{asset_prefix}/reference_clip_mosaics_{camera}.tif",
                        f"outputs/{project.lower()}/{asset_prefix}/reference_measurement_zone_{row_value}_{range_value}.tif",
                        f"outputs/{project.lower()}/{asset_prefix}/reference_vegetation_cover_{veg_suffix}.tif",
                        f"outputs/{project.lower()}/{asset_prefix}/report_{operator.lower()}.pdf",
                        f"outputs/{project.lower()}/{asset_prefix}/plot_layout_{flight_id:04d}.geojson",
                    )
                )
                geotiff_rows.append(
                    (
                        geo_id,
                        f"geotiffs/{location.lower()}/{asset_prefix}/low_res_enhanced_orthomosaic_{variant}.tfw",
                        f"geotiffs/{location.lower()}/{asset_prefix}/acre_low_res_enhanced_orthomosaic_{flight_id:04d}.tif",
                        f"geotiffs/{location.lower()}/{asset_prefix}/low_res_orthomosaic_{variant}.tfw",
                        f"geotiffs/{location.lower()}/{asset_prefix}/low_res_orthomosaic_{flight_id:04d}.tif",
                    )
                )
                thermal_rows.append(
                    (
                        thermal_id,
                        row_value,
                        range_value,
                        f"thermal/{project.lower()}/{asset_prefix}/{thermal_suffix}_clip_{row_value}_{range_value}.tif",
                    )
                )
                rgb_rows.append(
                    (
                        plot_id,
                        row_value,
                        range_value,
                        f"rgb/{location.lower()}/{asset_prefix}/{rgb_suffix}_clip_{row_value}_{range_value}.png",
                    )
                )
                veg_rows.append(
                    (
                        veg_id,
                        row_value,
                        range_value,
                        f"vegbw/{location.lower()}/{asset_prefix}/{veg_suffix}_clip_{row_value}_{range_value}.png",
                    )
                )
                shapefile_rows.append(
                    (
                        shape_id,
                        f"shape/{location.lower()}/{asset_prefix}/plot_grid_{variant}.shp",
                        f"shape/{location.lower()}/{asset_prefix}/outline_{flight_id:04d}.dbf",
                        f"shape/{location.lower()}/{asset_prefix}/outline_{flight_id:04d}.prj",
                        f"shape/{location.lower()}/{asset_prefix}/outline_{flight_id:04d}.shp",
                        f"shape/{location.lower()}/{asset_prefix}/outline_{flight_id:04d}.shx",
                        f"shape/{location.lower()}/{asset_prefix}/polygons_{variant}.prj",
                        f"shape/{location.lower()}/{asset_prefix}/polygons_{variant}.shp",
                        f"shape/{location.lower()}/{asset_prefix}/polygons_{variant}.shx",
                    )
                )
                raw_rows.append(
                    (
                        raw_id,
                        f"raw/{camera}/{location.lower()}/{asset_prefix}/IMG_{flight_id:04d}_{capture_height}m_{overlap}ov.tif",
                    )
                )
                measurement_rows.append((measurement_id, thermal_id, plot_id, veg_id))
                flight_rows.append(
                    (
                        flight_id,
                        flight_date,
                        location,
                        camera,
                        project,
                        output_id,
                        geo_id,
                        measurement_id,
                        shape_id,
                        raw_id,
                    )
                )

            cursor.executemany(
                """
                INSERT INTO Outputs (
                    Output_id, Bundle, Clip_mosaics, Colormap_GLI, Colormap_veg,
                    fix_BL, fix_BR, fix_TL, Fix_TR, Plot_summary, Plot_data,
                    Plot_layout_diagram, Reference_clip_mosaics,
                    Reference_clip_mosaic_measurement_zone,
                    Reference_clip_mosaic_vegetation_cover, Report, Plot_layout
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                output_rows,
            )
            cursor.executemany(
                """
                INSERT INTO Geotiffs (
                    Geo_ID, Low_res_enhanced_orthomosaic_tfw,
                    ACRE_low_res_enhanced_orthomosaic_tif, Low_res_orthomosaic_tfw,
                    Low_res_orthomosaic_tif
                ) VALUES (%s, %s, %s, %s, %s)
                """,
                geotiff_rows,
            )
            cursor.executemany(
                "INSERT INTO Thermal (T_ID, row, range, Clip) VALUES (%s, %s, %s, %s)",
                thermal_rows,
            )
            cursor.executemany(
                "INSERT INTO RGB_plot_seperated (P_ID, row, range, Clip) VALUES (%s, %s, %s, %s)",
                rgb_rows,
            )
            cursor.executemany(
                "INSERT INTO VegBW (V_ID, row, range, Clip) VALUES (%s, %s, %s, %s)",
                veg_rows,
            )
            cursor.executemany(
                """
                INSERT INTO shapefile (
                    Shape_id, Plot_grid, Outline_dbf, Outline_prj, Outline_shp,
                    Outline_shx, Polygons_prj, Polygons_shp, Polygons_shx
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                shapefile_rows,
            )
            cursor.executemany(
                "INSERT INTO RawIMG (Raw_ID, IMG) VALUES (%s, %s)",
                raw_rows,
            )
            cursor.executemany(
                "INSERT INTO Measurement_Diagrams (Measurement_ID, T_ID, P_ID, V_ID) VALUES (%s, %s, %s, %s)",
                measurement_rows,
            )
            cursor.executemany(
                """
                INSERT INTO Flights (
                    Flight_ID, Date, Location, Camera, Project, Output_Id,
                    Geo_ID, Measurement_ID, Shape_id, Raw_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                flight_rows,
            )
    return len(flight_rows)
