import sqlite3
from sentence_transformers import SentenceTransformer
import pickle
import psycopg2

embedding_model = SentenceTransformer("BAAI/bge-m3", trust_remote_code=True, truncate_dim =384)

def connect_postgres_tool(dbname: str ="aiagent", user: str ="postgres", password: str ="JaanuK@2004", host: str = "localhost", port: int = 5432) -> str:
    """Connect to PostgreSQL and return connection status."""
    try:
        conn = psycopg2.connect(dbname=dbname, user=user, password=password, host=host, port=port)
        print("[Tool] DB connected!")
        global global_conn
        global_conn = conn
        
        generate_table_embeddings()
        
        return "Database connected successfully"
    except Exception as e:
        print("[Tool] Failed to connect:", e)
        return f"Connection failed: {str(e)}"
    
def init_embeddings_db():
    """Initialize SQLite database for embeddings storage."""
    conn = sqlite3.connect('embeddings.db')
    cursor = conn.cursor()
    cursor.executescript('''
        DROP TABLE IF EXISTS table_embeddings;
        CREATE TABLE IF NOT EXISTS table_embeddings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            schema_name TEXT,
            table_name TEXT,
            columns TEXT,
            description TEXT,
            embedding BLOB,
            UNIQUE(schema_name, table_name)
        )
    ''')
    conn.commit()
    conn.close()

def create_table_description(table_name, columns, schema_name="public"):
    """Create a descriptive text for a table that can be embedded."""
    column_descriptions = []
    for col in columns:
        if " (" in col and col.endswith(")"):
            col_name, col_type = col.split(" (", 1)
            col_type = col_type.rstrip(")")
            column_descriptions.append(f"{col_name} of type {col_type}")
        else:
            column_descriptions.append(col)
    
    description = f"Table {table_name} in {schema_name} schema contains columns: {', '.join(column_descriptions)}"
    return description


def generate_table_embeddings():
    """Generate and store table embeddings in SQLite (sqlite-vec compatible)."""
    try:
        init_embeddings_db()
        
        public_query = """
            SELECT table_name, column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = 'public'
            ORDER BY table_name, ordinal_position;
        """
        
        section1_query = """
            SELECT table_name, column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = 'section1'
            ORDER BY table_name, ordinal_position;
        """
        
        with global_conn.cursor() as cur:
            cur.execute(public_query)
            public_rows = cur.fetchall()
            
            cur.execute(section1_query)
            section1_rows = cur.fetchall()

        public_schema = {}
        for table, column, dtype in public_rows:
            public_schema.setdefault(table, []).append(f"{column} ({dtype})")

        section1_schema = {}
        for table, column, dtype in section1_rows:
            section1_schema.setdefault(table, []).append(f"{column} ({dtype})")

        embed_conn = sqlite3.connect('embeddings.db')
        cursor = embed_conn.cursor()
        
        for table_name, columns in public_schema.items():
            description = create_table_description(table_name, columns, "public")
            embedding = embedding_model.encode([description])[0]
            blob = embedding.astype("float32").tobytes()
            
            cursor.execute('''
                INSERT OR REPLACE INTO table_embeddings 
                (schema_name, table_name, columns, description, embedding)
                VALUES (?, ?, ?, ?, ?)
            ''', ("public", table_name, str(columns), description, blob))
        
        for table_name, columns in section1_schema.items():
            description = create_table_description(table_name, columns, "section1")
            embedding = embedding_model.encode([description])[0]
            blob = embedding.astype("float32").tobytes()
            
            cursor.execute('''
                INSERT OR REPLACE INTO table_embeddings 
                (schema_name, table_name, columns, description, embedding)
                VALUES (?, ?, ?, ?, ?)
            ''', ("section1", table_name, str(columns), description, blob))
        
        embed_conn.commit()
        embed_conn.close()
        
        print(f"[Tool] Generated and stored sqlite-vec compatible embeddings.")
        
    except Exception as e:
        print(f"[Tool] Error generating table embeddings: {e}")


if __name__ == "__main__":
    connect_postgres_tool()
    generate_table_embeddings()