from sqlalchemy import text

from app.db import Base, engine


def main():
    with engine.begin() as conn:
        Base.metadata.create_all(conn)
        if conn.dialect.name == "postgresql":
            conn.execute(text("""
                CREATE OR REPLACE FUNCTION prevent_history_changes()
                RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    RAISE EXCEPTION 'Delivery history is append-only';
                END;
                $$;
            """))
            conn.execute(text("""
                CREATE OR REPLACE TRIGGER append_only_delivery_history
                BEFORE UPDATE OR DELETE OR TRUNCATE ON delivery_history
                FOR EACH STATEMENT EXECUTE FUNCTION prevent_history_changes();
            """))


if __name__ == "__main__":
    main()

