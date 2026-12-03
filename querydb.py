import duckdb

con = duckdb.connect("dowsing_machine.duckdb", read_only=True)

con.sql("SHOW ALL TABLES").show()

# Row counts for the top-level tables (child tables have "__" in the name)
con.sql("""
    SELECT table_name, estimated_size AS approx_rows
    FROM duckdb_tables()
    WHERE schema_name = 'pokeapi_raw'
      AND table_name NOT LIKE '%\\_\\_%' ESCAPE '\\'
      AND table_name NOT LIKE '\\_dlt%' ESCAPE '\\'
    ORDER BY table_name
""").show()

con.sql("""
    SELECT id, name, height, weight, base_experience
    FROM pokeapi_raw.pokemon
    ORDER BY id
""").show()
