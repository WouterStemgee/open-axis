def load(cursor, table):
    cursor.execute("SELECT id, qty FROM inventory.items WHERE id = %s")
    cursor.execute(
        """
        INSERT INTO suppliers (name) VALUES (%s)
        """
    )
    template = f"SELECT * FROM {table}"  # an interpolated name is not a table
    cursor.execute(template.replace("*", "id"), ())
    return "Select a file from the list"
